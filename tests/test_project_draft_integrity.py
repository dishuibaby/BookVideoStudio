"""Exercise mirror publication races and preflight/export parity using local assets."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import wave

from PIL import Image, ImageDraw

workspace = Path(__file__).resolve().parent.parent
root = Path(tempfile.mkdtemp(prefix="draft-integrity-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.core import Project, Shot
from app.draft import _package_shot_image
from app.media import cropped_image, media_file_digest
from fastapi.testclient import TestClient
from studio_project_queue import ProjectQueue


async def check_queue_wakeup():
    scanned = asyncio.Event()
    tasks = SimpleNamespace(queue=SimpleNamespace(plans=lambda **_: scanned.set() or []))
    driver = ProjectQueue(tasks, None, None)
    task = asyncio.create_task(driver.run(lambda: False))
    try:
        await scanned.wait()
        scanned.clear()
        driver.notify()
        await asyncio.wait_for(scanned.wait(), timeout=0.2)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def check_draft_image_packaging():
    folder = root / "image-packaging"
    folder.mkdir()
    plain, alpha, rotated = (folder / name for name in ("plain.png", "alpha.png", "rotation.png"))
    out = folder / "out.png"
    image = Image.new("RGB", (32, 64), "navy")
    ImageDraw.Draw(image).rectangle((5, 7, 24, 35), fill="orange")
    image.save(plain, compress_level=1)
    image.convert("RGBA").save(alpha)
    rotation = Image.Exif()
    rotation[274] = 6
    image.save(rotated, exif=rotation)
    for source, crop in ((plain, [0, 0, 1, 1]), (plain, [0.25, 0, 0.75, 1]),
                         (alpha, [0, 0, 1, 1]), (rotated, [0, 0, 1, 1])):
        expected = cropped_image(source, crop)
        assert _package_shot_image(source, crop, out) == expected.size
        with Image.open(out) as actual:
            assert actual.mode == "RGB" and actual.tobytes() == expected.tobytes()
        if source == plain and crop == [0, 0, 1, 1]:
            assert media_file_digest(out) == media_file_digest(plain)


def check_mirrors():
    store = server.store
    first = Project(title="Original")
    other = Project(title="Independent")
    store.save(first)
    store.save(other)
    entered, release = threading.Event(), threading.Event()
    wrote = store._write_project_mirror

    def pause_mirror(pid, data, preserve_previous):
        if pid == first.id and data["title"] == "Original":
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test did not release the mirror")
        wrote(pid, data, preserve_previous)

    with ThreadPoolExecutor(max_workers=3) as pool, patch.object(store, "_write_project_mirror", pause_mirror):
        publishing = pool.submit(store._publish_project_mirror, first.id)
        try:
            assert entered.wait(2)
            with sqlite3.connect(store.db, timeout=0.2) as db:
                db.execute("BEGIN IMMEDIATE")
            other.title = "Independent edit"
            pool.submit(store.save, other).result(timeout=2)
            edit = store.load(first.id)
            edit.title = "Latest edit"
            saving = pool.submit(store.save, edit)
            end = time.monotonic() + 2
            while store.load(first.id).title != "Latest edit" and time.monotonic() < end:
                time.sleep(0.02)
            assert store.load(first.id).title == "Latest edit"
        finally:
            release.set()
        publishing.result(timeout=2)
        saving.result(timeout=2)
    mirror = store.project_dir(first) / "project.json"
    assert json.loads(mirror.read_text(encoding="utf-8"))["title"] == "Latest edit"
    assert not store.project_mirror_pending(first.id)

    edit = store.load(first.id)
    edit.title = "Committed during mirror failure"
    with patch.object(store, "_write_project_mirror", side_effect=OSError("fixture: disk temporarily unavailable")):
        store.save(edit)
    assert store.project_mirror_pending(first.id)
    assert store.load(first.id).title == edit.title
    store.repair_project_mirrors()
    assert not store.project_mirror_pending(first.id)
    assert json.loads(mirror.read_text(encoding="utf-8"))["title"] == edit.title


def check_draft():
    project = Project(title="Shared preflight", working_text="Fixture", bgm_mode="none")
    folder = server.store.project_dir(project)
    image, audio = folder / "scene.bmp", folder / "speech.wav"
    Image.new("RGB", (180, 320), "navy").save(image)
    with wave.open(str(audio), "wb") as speech:
        speech.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        speech.writeframes(b"\0\0" * 32000)
    project.shots = [Shot(text="Fixture", image=str(image), audio=str(audio), duration_us=2_000_000,
                         subtitles=[{"text": "Fixture", "start_us": 0, "end_us": 1_900_000}])]
    server.store.save(project)

    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

        def preflight():
            rows = client.get("/api/projects/page", params={"q": project.title}).raise_for_status().json()["projects"]
            return rows[0]["export_blockers"]

        def export(**options):
            payload = {"draft_root": str(root / "drafts"), **options}
            response = client.post(f"/api/projects/{project.id}/export", json=payload)
            task_id = response.raise_for_status().json()["task_id"]
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline:
                task = client.get(f"/api/tasks/{task_id}").raise_for_status().json()
                if task["status"] not in {"queued", "running", "cancelling"}:
                    return task
                time.sleep(0.025)
            raise AssertionError("Export did not finish")

        def same_error(fragment):
            blockers = preflight()
            task = export()
            assert task["status"] == "failed"
            assert fragment in blockers[0] and task["error"] == blockers[0]

        same_error("图片近乎纯色")
        frame = Image.new("RGB", (180, 320), "navy")
        ImageDraw.Draw(frame).rectangle((30, 80, 150, 240), fill="orange")
        frame.save(image)
        editing = server.store.load(project.id)
        editing.shots[0].duration_us = 2_500_000
        server.store.save(editing)
        same_error("时长与音频不一致")
        editing.shots[0].duration_us = 2_000_000
        server.store.save(editing)
        (folder / "cover").mkdir()
        cover = folder / "cover" / "cover.png"
        cover.write_bytes(b"not a picture")
        server.store.set_setting(f"studio_cover:{project.id}", {"first_frame": True})
        same_error("封面无法读取")
        frame.save(cover)
        assert not preflight()
        task = export()
        assert task["status"] == "succeeded", task["error"]
        first_path = task["result"]["export_path"]
        assert (Path(first_path) / "draft_content.json").is_file()
        frame_us = round(1_000_000 / project.fps)
        for first_frame in (True, False):
            server.store.set_setting(f"studio_cover:{project.id}", {"first_frame": first_frame})
            draft_path = first_path if first_frame else export(overwrite_existing=False)["result"]["export_path"]
            content = json.loads((Path(draft_path) / "draft_content.json").read_text(encoding="utf-8"))
            [caption] = next(track["segments"] for track in content["tracks"] if track["name"] == "字幕")
            assert caption["target_timerange"]["start"] == frame_us
            assert content["duration"] == 2_000_000
        server.store.set_setting(f"studio_cover:{project.id}", {"first_frame": True})
        # Re-export with the cover so the latest receipt still matches this variant.
        first_path = export()["result"]["export_path"]
        assert export(only_missing=True)["result"]["export_path"] == first_path

        def check_opacity(path, expected):
            content = json.loads((Path(path) / "draft_content.json").read_text(encoding="utf-8"))
            [segment] = next(track["segments"] for track in content["tracks"] if track["name"] == "底部免责声明")
            material = next(item for item in content["materials"]["texts"] if item["id"] == segment["material_id"])
            assert material["global_alpha"] == expected
            assert segment["clip"]["alpha"] == 1

        check_opacity(first_path, 0.26)
        for opacity in (0, 0.63, 1):
            saved = client.put(f"/api/projects/{project.id}", json={"disclaimer_opacity": opacity})
            assert saved.raise_for_status().json()["project"]["disclaimer_opacity"] == opacity
            result = export(only_missing=True, overwrite_existing=False)["result"]
            assert result["export_path"] != first_path
            first_path = result["export_path"]
            check_opacity(first_path, opacity)
        assert export(only_missing=True)["result"]["export_path"] == first_path

        before = image.stat()
        ImageDraw.Draw(frame).rectangle((30, 80, 150, 240), fill="yellow")
        frame.save(image)
        os.utime(image, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert (image.stat().st_size, image.stat().st_mtime_ns) == (before.st_size, before.st_mtime_ns)
        task = export(only_missing=True, overwrite_existing=False)
        assert task["status"] == "succeeded", task["error"]
        replacement_path = task["result"]["export_path"]
        assert replacement_path != first_path and (Path(replacement_path) / "draft_content.json").is_file()
        assert export(only_missing=True)["result"]["export_path"] == replacement_path
        other_root = root / "drafts-other"
        task = export(only_missing=True, draft_root=str(other_root))
        assert task["status"] == "succeeded", task["error"]
        assert Path(task["result"]["export_path"]).parent == other_root
        server.store.set_setting("draft_root", str(other_root))
        previous = server.store.load(project.id)
        previous_media_hash = previous.exports[-1]["source_media_hash"]
        server.store.save_copy_review(previous, previous.working_text, 0)
        ImageDraw.Draw(frame).rectangle((30, 80, 150, 240), fill="green")
        frame.save(image)
        os.utime(image, ns=(before.st_atime_ns, before.st_mtime_ns))
        queue_uri = f"/api/projects/{project.id}/queue"
        preview = client.post(queue_uri + "/preview", json={"mode": "export"}).raise_for_status().json()
        assert preview["export_path"] == task["result"]["export_path"]
        plan = client.post(queue_uri, json={"mode": "export", "signature": preview["signature"]})
        plan_id = plan.raise_for_status().json()["plan"]["id"]
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            plans = client.get("/api/project-queue").raise_for_status().json()["plans"]
            queued = next(plan for plan in plans if plan["id"] == plan_id)
            if queued["status"] not in {"queued", "running"}:
                break
            time.sleep(0.025)
        assert queued["status"] == "succeeded", queued
        assert server.store.load(project.id).exports[-1]["source_media_hash"] != previous_media_hash

        # A multi-track playlist replaces the old selection when the draft is packed.
        bgm_folder = folder / "bgm"
        bgm_folder.mkdir()
        old = bgm_folder / "old.wav"
        old.write_bytes(b"invalid legacy selection")
        playlist = [bgm_folder / f"part-{index}.wav" for index in range(2)]
        for part in playlist:
            part.write_bytes(audio.read_bytes())
        editing = server.store.load(project.id)
        editing.bgm_mode, editing.bgm = "custom", str(old)
        server.store.save(editing)
        server.store.set_setting(f"studio_bgm_playlist:{project.id}", list(map(str, playlist)))
        assert not preflight()
        task = export()
        assert task["status"] == "succeeded", task["error"]

        # Only the six book music pools supply new shared selections.
        legacy = root / "assets" / "music" / "old.wav"
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(audio.read_bytes())
        server.store.set_setting("asset_library_root", str(legacy.parent.parent))
        data = client.get("/api/assets/music").raise_for_status().json()
        assert not data["tracks"] and len(data["catalog"]) == 6
        assert sum(map(len, data["catalog"].values())) == 23
        song = Path(data["root"]) / "历史厚重" / "故宫的记忆.wav"
        song.parent.mkdir(parents=True, exist_ok=True)
        song.write_bytes(audio.read_bytes())
        ignored = song.parent.parent / "other.wav"
        ignored.write_bytes(audio.read_bytes())
        [track] = client.get("/api/assets/music").raise_for_status().json()["tracks"]
        assert track["path"] == str(song)
        assert client.get("/api/media", params={"path": str(song)}).content == song.read_bytes()
        assert client.get("/api/media", params={"path": str(ignored)}).status_code == 404

        def select(*paths):
            return client.put(f"/api/projects/{project.id}/bgm", json={
                "updated": server.store.load(project.id).updated, "paths": list(map(str, paths))})

        assert select(legacy).status_code == select(ignored).status_code == 400
        server.store.set_setting(f"studio_bgm_playlist:{project.id}", [str(legacy)])
        assert select(legacy, song).raise_for_status().json()["project"]["bgm_playlist"] == [str(legacy), str(song)]
        assert select(song).raise_for_status().json()["project"]["bgm"] == str(song)
        task = export()
        assert task["status"] == "succeeded", task["error"]
        draft = Path(task["result"]["export_path"]) / "draft_content.json"
        assert len(json.loads(draft.read_text(encoding="utf-8"))["materials"]["audios"]) >= 2


if __name__ == "__main__":
    asyncio.run(check_queue_wakeup())
    check_draft_image_packaging()
    check_mirrors()
    check_draft()
    print("PASS: mirror saves keep the latest version without a database write lock; preflight agrees with actual export")
