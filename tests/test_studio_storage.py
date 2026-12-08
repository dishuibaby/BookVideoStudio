"""Offline regression for directory migration and automatic material archives."""
import errno
import json
import os
import sqlite3
import sys
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import patch

workspace = Path(__file__).resolve().parents[1]
fixture = Path(tempfile.mkdtemp(prefix="studio-storage-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(fixture / "old-data")
sys.path.insert(0, str(workspace / "backend"))

import server
from fastapi.testclient import TestClient
from PIL import Image
from studio_storage import schedule_migration, startup_data_directory, storage_status
import studio_archive
import studio_storage


def until(condition):
    for _ in range(160):
        if result := condition():
            return result
        time.sleep(.025)
    raise AssertionError("等待本地归档任务超时")


def sample_media(directory):
    directory.mkdir(parents=True, exist_ok=True)
    image, audio = directory / "chosen.png", directory / "chosen.wav"
    Image.new("RGB", (180, 320), "#135270").save(image)
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(b"\0\0" * 16000)
    return image, audio


source = server.store.root
project = server.Project()
project.title = "迁移归档验证"
project.working_text = project.original_text = "一镜测试口播。"
folder = server.store.project_dir(project)
image, audio = sample_media(folder / "samples")
reference = folder / "samples" / "reference.png"
reference.write_bytes(image.read_bytes())
project.shots = [server.Shot(text=project.working_text, image=str(image), audio=str(audio),
                            duration_us=1_000_000, reference=str(reference))]
project.storyboard_text_hash = server.digest(project.working_text)
server.store.save(project)

config = fixture / "boot" / "storage.json"
dest = fixture / "new-data"
dest.mkdir()
original_mirror = (folder / "project.json").read_bytes()
rejected = fixture / "not-empty"
rejected.mkdir()
(rejected / "keep.txt").write_text("unchanged", encoding="utf-8")
for invalid_path in (source / "nested", rejected):
    try:
        schedule_migration(config, source, str(invalid_path))
    except ValueError:
        pass
    else:
        raise AssertionError("Unsafe destination accepted")

# Leave a real SQLite WAL connection open while making the database snapshot.
connection = sqlite3.connect(source / "state.sqlite3")
with connection:
    connection.execute("INSERT INTO settings VALUES (?,?)",
                       ("migration_wal_fixture", json.dumps(str(audio))))
schedule_migration(config, source, str(dest))
assert storage_status(config, source)["pending"] == str(dest)
assert startup_data_directory(config, source) == dest
connection.close()
assert storage_status(config, dest)["pending"] == ""
assert (folder / "project.json").read_bytes() == original_mirror
assert audio.is_file() and (source / "state.sqlite3").is_file()
relocated = server.bridge.StudioStore(dest)
copy = relocated.load(project.id)
assert Path(copy.shots[0].audio) == dest / audio.relative_to(source)
assert Path(copy.shots[0].reference) == dest / reference.relative_to(source)
assert Path(copy.shots[0].audio).read_bytes() == audio.read_bytes()
assert Path(relocated.setting("migration_wal_fixture")) == Path(copy.shots[0].audio)
assert not server.bridge.stale_materials(copy)
copy.shots[0].reference = str(dest / "unrelated.png")
assert server.bridge.stale_materials(copy) == {copy.shots[0].id: ["image"]}
assert json.loads((relocated.project_dir(copy) / "project.json").read_text(encoding="utf-8"))["shots"][0]["audio"] == copy.shots[0].audio

# A target that becomes occupied after scheduling leaves the live source selected.
failed_dest = fixture / "race-target"
schedule_migration(config, dest, str(failed_dest))
failed_dest.mkdir()
(failed_dest / "existing.txt").write_text("retain", encoding="utf-8")
assert startup_data_directory(config, source) == dest
assert storage_status(config, dest)["error"]
assert (failed_dest / "existing.txt").read_text() == "retain"
print("PASS: copied SQLite WAL, rebased asset references, retained original data and rejected conflicting destinations")

# Inject an unavailable device after copying has started. Reboot must still select the prior library.
interrupted = fixture / "unplugged-migration-target"
schedule_migration(config, dest, str(interrupted))


def interrupted_copy(src, target, **kwargs):
    assert Path(src) == dest and Path(target) == interrupted and kwargs["dirs_exist_ok"]
    (interrupted / "partial.wav").write_bytes(b"partial transfer")
    raise OSError(errno.ENODEV, "fixture: destination device disconnected")


with patch.object(studio_storage.shutil, "copytree", side_effect=interrupted_copy):
    assert startup_data_directory(config, source) == dest
assert startup_data_directory(config, source) == dest
assert storage_status(config, dest)["error"] and not storage_status(config, dest)["pending"]
assert not (interrupted / "state.sqlite3").exists()
assert Path(relocated.load(project.id).shots[0].audio).read_bytes() == audio.read_bytes()
retry = fixture / "reconnected-migration-target"
schedule_migration(config, dest, str(retry))
assert startup_data_directory(config, source) == retry
assert Path(server.bridge.StudioStore(retry).load(project.id).shots[0].audio).read_bytes() == audio.read_bytes()

# An interrupted archive never publishes its staged files or overwrites a completed package.
external_archive = fixture / "external-archive"
prior = studio_archive.archive_shots(external_archive, project, lambda: None)
prior_audio = (prior / "001-audio.wav").read_bytes()
original_copy2 = studio_archive.shutil.copy2
project.shots[0].audio = str(reference.with_suffix(".wav"))
Path(project.shots[0].audio).write_bytes(prior_audio + b"\x00\x00")


def unplug_archive(src, target):
    if Path(src).suffix == ".wav":
        Path(target).write_bytes(b"partial")
        raise OSError(errno.ENODEV, "fixture: archive device disconnected")
    return original_copy2(src, target)


with patch.object(studio_archive.shutil, "copy2", side_effect=unplug_archive):
    try:
        studio_archive.archive_shots(external_archive, project, lambda: None)
    except OSError as exc:
        assert exc.errno == errno.ENODEV
    else:
        raise AssertionError("archive reported success after device failure")
assert list(external_archive.iterdir()) == [prior]
assert (prior / "001-audio.wav").read_bytes() == prior_audio
recovered = studio_archive.archive_shots(external_archive, project, lambda: None)
assert recovered != prior and (recovered / "001-audio.wav").read_bytes() == prior_audio + b"\x00\x00"
project.shots[0].audio = str(audio)
assert studio_archive.archive_shots(external_archive, project, lambda: None) == prior
(prior / "001-audio.wav").write_bytes(b"truncated")
try:
    studio_archive.archive_shots(external_archive, project, lambda: None)
except ValueError as exc:
    assert "归档目录中的文件不完整" in str(exc)
else:
    raise AssertionError("truncated completed archive was reused")
print("PASS: interrupted migration stays on the original library and interrupted archive can be retried")

route = f"/api/projects/{project.id}"
with TestClient(server.app, base_url="http://127.0.0.1") as client:
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
    default = fixture / "global-archives"
    custom = fixture / "project-archives"
    client.put("/api/settings", json={"archive_root": str(default)}).raise_for_status()
    client.put(route, json={"archive_root": str(custom)}).raise_for_status()
    get_project = lambda: client.get(route).raise_for_status().json()["project"]
    archive = Path(until(lambda: get_project()["archive_path"]))
    assert archive.parent == custom
    assert set(item.name for item in archive.iterdir()) == {"001-image.png", "001-audio.wav"}
    assert (archive / "001-image.png").read_bytes() == image.read_bytes()
    assert (archive / "001-audio.wav").read_bytes() == audio.read_bytes()

    draft = fixture / "external-draft"
    materials = draft / "materials"
    materials.mkdir(parents=True)
    backup = materials / "draft-narration.wav"
    backup.write_bytes(audio.read_bytes())
    (materials / "unused.wav").write_bytes(audio.read_bytes())
    (materials / "draft-image.png").write_bytes(image.read_bytes())
    (draft / "hu-buddy-manifest.json").write_text(json.dumps({"materials": [
        {"path": "materials/draft-narration.wav"}, {"path": "materials/draft-image.png"},
    ]}), encoding="utf-8")

    with patch.object(server, "build_draft", return_value={"path": str(draft), "name": "local-fixture"}):
        job = client.post(route + "/export", json={"draft_root": str(fixture / "draft-root")}).raise_for_status().json()
        until(lambda: client.get("/api/tasks/" + job["task_id"]).json()["status"] == "succeeded")
        files = until(lambda: list((archive / "draft-audio").rglob("*.wav")))
    assert [item.name for item in files] == ["draft-narration.wav"]
    assert files[0].read_bytes() == backup.read_bytes()
    assert len(list(archive.rglob("*.png"))) == 1
    assert not list(default.glob("*"))

    client.put(route, json={"archive_root": ""}).raise_for_status()
    new_package = Path(until(lambda: get_project()["archive_path"]))
    assert new_package.parent.parent == default
    assert list(new_package.rglob("draft-narration.wav"))
    print("PASS: automated archive, project override, shared default and exact draft audio allowlist")

    assert client.put("/api/storage/data-directory", json={"path": str(fixture / "unavailable")}).status_code == 409
    restart_called = []
    with patch.object(server.bridge, "DATA_DIR_OVERRIDE", None), patch.object(server.bridge, "STORAGE_CONFIG", config):
        server.app.state.restart_backend = lambda: restart_called.append(True)
        path = fixture / "planned-next"
        response = client.put("/api/storage/data-directory", json={"path": str(path)}).raise_for_status()
        assert Path(response.json()["pending"]) == path
        until(lambda: not server.tasks.has_active())
        assert client.post("/api/storage/restart", json={}).status_code == 202
        until(lambda: restart_called)
    print("PASS: local migration scheduler and restart request")
