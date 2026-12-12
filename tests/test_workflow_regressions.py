"""Offline business regressions using the prior local project copy and WAV."""

import json
import asyncio
import base64
import hashlib
import io
import os
import shutil
import sys
import tempfile
import time
import threading
import wave
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

workspace = Path(__file__).resolve().parent.parent
root = Path(tempfile.mkdtemp(prefix="workflow-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
import httpx
from app.core import Secrets
from app.storyboard_state import require_current_storyboard
from fastapi.testclient import TestClient
from PIL import Image


def block(*args, **kwargs):
    raise OSError("回归测试禁止外部网络及凭证写入")


async def block_async(*args, **kwargs):
    block()


httpx.HTTPTransport.handle_request = block
httpx.AsyncHTTPTransport.handle_async_request = block_async
Secrets.get = classmethod(lambda cls, *args: "")
Secrets.set = classmethod(block)

sample_manifest = Path(sys.argv[1]).resolve()
sample_wav = Path(sys.argv[2]).resolve()


def result(client, response, status="succeeded"):
    response.raise_for_status()
    tid = response.json()["task_id"]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        job = client.get(f"/api/tasks/{tid}").json()
        if job["status"] not in ("queued", "running", "cancelling"):
            assert job["status"] == status, job["error"]
            return job
        time.sleep(.025)
    raise AssertionError("任务未到终态")


def create(client, data):
    return client.post("/api/projects", json=data).raise_for_status().json()["project"]


def check_historical_records():
    journal = root / "records-fixture"
    journal.mkdir()
    manager = server.bridge.TaskManager(journal)
    tid = "a" * 32
    stamp = server.now()
    record = {"id": tid, "project_id": "fixture-project", "created": stamp,
              "cache_hits": [{"created": stamp, "model": "fixture"}]}
    receipt = journal / f"{tid}.json"
    server.atomic_json(receipt, record)
    with patch.object(manager, "_read_record", wraps=manager._read_record) as read:
        first = list(manager.cache_hits_since(""))
        assert list(manager.cache_hits_since("")) == first and read.call_count == 1
        record["cache_hits"][0]["model"] = "updated fixture"
        server.atomic_json(receipt, record)
        after = list(manager.cache_hits_since(""))
        assert read.call_count == 2
        assert after[0][0] == tid and after[0][3]["model"] == "updated fixture"
        assert not list(manager.cache_hits_since("9999"))


check_historical_records()


with TestClient(server.app, base_url="http://127.0.0.1") as client:
    # Readiness and caller boundary.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/session").status_code == 403
    assert client.post("/api/session", headers={"X-Studio-Client": "workbench", "Origin": "https://audit.example"}).status_code == 403
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
    task_fixture = create(client, {"working_text": "Task fixture", "shots": [{"text": "Task fixture"}]})
    fixture_pid = task_fixture["id"]
    fixture_shot = task_fixture["shots"][0]["id"]
    queue_args = {"pid": fixture_pid, "payload": {"shot_ref": fixture_shot}}
    with patch.object(server.store, "load", wraps=server.store.load) as load:
        signature, outputs = server._prepare_queue_request("images", queue_args)
        assert load.call_count == 1 and outputs == {fixture_shot: ""}
    change = server.store.load(fixture_pid)
    change.shots[0].text = "New narration"
    server.store.save(change)
    assert server._queue_fingerprint("images", queue_args) != signature
    routes = {route.path: route.endpoint for route in server.app.routes if "POST" in (getattr(route, "methods", None) or ())}
    for old, current in (("shots/split", "split"), ("shots/prompts", "prompts"), ("shots/batch-images", "images"),
                         ("audio/batch", "audio/tts"), ("cover/suggest", "cover/extract"), ("export/jianying", "export")):
        assert routes[f"/api/projects/{{pid}}/{old}"] is routes[f"/api/projects/{{pid}}/{current}"]
    print("PASS: compatible URLs share commands and task receipts use one snapshot with fresh revalidation")
    source_text = "第一段发生在1900年。第二段说的是同一个人。"
    copy_text = "这是一份独立的口播稿。"
    review_project = create(client, {"original_text": source_text, "working_text": copy_text})
    review_pid = review_project["id"]
    review_route = f"/api/projects/{review_pid}"
    evidence_key = f"studio_wenpp_check:{review_pid}"
    evidence = {
        "status": "completed", "passed": True, "similarity": 5,
        "source_sha256": hashlib.sha256(source_text.encode()).hexdigest(),
        "copy_sha256": hashlib.sha256(copy_text.encode()).hexdigest(),
    }
    server.store.set_setting("copy_strict_wenpp_gate", True)
    try:
        server.store.set_setting(evidence_key, evidence)
        confirmed = client.post(review_route + "/copy/confirm", json={"updated": review_project["updated"]})
        unchanged = confirmed.raise_for_status().json()["project"]
        for patch_data in ({"original_text": "已经换过原文"}, {"working_text": "已经换过口播稿"}):
            changed = client.put(review_route, json={"updated": unchanged["updated"], **patch_data})
            changed = changed.raise_for_status().json()["project"]
            assert changed["wenpp_check"]["stale"] and not changed["copy_review"]
            assert client.post(review_route + "/copy/confirm", json={"updated": changed["updated"]}).status_code == 409
            assert client.post(review_route + "/split", json={"mode": "paragraph"}).status_code == 409
            unchanged = client.put(review_route, json={
                "updated": changed["updated"], "original_text": source_text, "working_text": copy_text
            }).raise_for_status().json()["project"]
        server.store.set_setting(evidence_key, {**evidence, "source_sha256": ""})
        assert client.get(review_route).raise_for_status().json()["project"]["wenpp_check"]["stale"]
        assert client.post(review_route + "/copy/confirm", json={"updated": unchanged["updated"]}).status_code == 409

        def check_while_source_changes(_source, _copy, *, evidence_path):
            editing = server.store.load(review_pid)
            editing.original_text = "检测进行中换了原文"
            server.store.save(editing)
            return evidence

        with patch.object(server.studio_wenpp, "run_wenpp_check", check_while_source_changes):
            finished = result(client, client.post(review_route + "/copy/wenpp-check"))
        assert finished["result"]["wenpp_check"]["stale"]
        assert server.store.setting(evidence_key)["source_sha256"] == ""
    finally:
        server.store.set_setting("copy_strict_wenpp_gate", False)

    for invalid in ({"shot_index": "abc"}, {"cue_index": 1.5}, {"cue_index": True},
                    {"shot_index": -1}, {"shot_index": 1}, {"cue_index": 1},
                    {"subtitle_y": []}, {"subtitle_size": "wrong"}, {"subtitle_color": "none"},
                    {"title_template_version": 27}, {"disclaimer_opacity": 9}):
        assert client.post(review_route + "/preview-frame", json=invalid).status_code == 400
    assert client.post(review_route + "/preview-frame", json={"shot_index": "0"}).headers["content-type"] == "image/png"
    print("PASS: WenPP binds both texts, and invalid media preview indices return 400")

    copy_source = source_text * 12
    guard = create(client, {"original_text": copy_source, "working_text": copy_source})
    guard_route = f"/api/projects/{guard['id']}/copy"

    async def fake_copy(api, *_):
        api.llm_finish_reason = finish_reason
        return model_output

    with patch.object(server, "_get_project_llm_profile", return_value={}), \
         patch.object(server, "_resolve_rewrite_round_profiles", return_value=[{}]), \
         patch.object(server.API, "__init__", return_value=None), patch.object(server.API, "llm", fake_copy):
        for action in ("clean", "targeted-revise"):
            for finish_reason, model_output in (("stop", copy_source[:len(copy_source) // 2]), ("length", copy_source)):
                rejected = result(client, client.post(f"{guard_route}/{action}"), status="failed")
                assert not (rejected.get("result") or {}).get("copy_candidate")
            finish_reason, model_output = "stop", copy_source
            assert result(client, client.post(f"{guard_route}/{action}"))["result"]["copy_candidate"]["after"] == copy_source
        model_output = copy_source[:len(copy_source) // 2].replace("1900", "1980", 1) + "\n\n" + copy_source[len(copy_source) // 2:]
        formatted = client.post(guard_route + "/format-paragraphs", json={"save": True}).raise_for_status().json()
        assert not formatted["used_ai"] and "1980" not in formatted["project"]["original_text"]
        model_output = "第一段发生在1900年。\n\n第二段说的是同一个人。"
        formatted = client.post(guard_route + "/format-paragraphs", json={
            "text": "第一段发生在1900年第二段说的是同一个人"
        }).raise_for_status().json()
        assert formatted == {"text": model_output, "used_ai": True}
        model_output = "本书售价20.26元。"
        formatted = client.post(guard_route + "/format-paragraphs", json={"text": "本书售价2026元"}).raise_for_status().json()
        assert not formatted["used_ai"] and "2026" in formatted["text"]
        model_output = "A boatis waiting."
        formatted = client.post(guard_route + "/format-paragraphs", json={"text": "A boat\nis waiting."}).raise_for_status().json()
        assert formatted == {"text": "A boat is waiting.", "used_ai": False}
        model_output = "The boat? Is ready."
        formatted = client.post(guard_route + "/format-paragraphs", json={"text": "The boat Is ready."}).raise_for_status().json()
        assert formatted == {"text": model_output, "used_ai": True}
    print("PASS: truncated copy is rejected and paragraph formatting preserves facts")

    listing = create(client, {"working_text": copy_text, "shots": [{"text": copy_text}]})
    listed_project = server.store.load(listing["id"])
    fixtures = server.store.project_dir(listed_project)
    asset = fixtures / "first-image.png"
    asset.touch()
    cover_path = fixtures / "cover" / "cover.png"
    cover_path.parent.mkdir()
    Image.new("RGB", (900, 1600), "#416865").save(cover_path)
    listed_project.shots[0].image = str(asset)
    server.store.save(listed_project)
    server.store.set_setting("studio_cover:" + listed_project.id, {"first_frame": True})

    def listed_row():
        rows = client.get("/api/projects").raise_for_status().json()["projects"]
        assert rows == sorted(rows, key=lambda row: row["updated"], reverse=True)
        return next(row for row in rows if row["id"] == listed_project.id)

    listed = listed_row()
    assert listed["img_done"] == 1 and listed["audio_done"] == 0 and listed["shot_count"] == 1
    assert listed["export_blockers"] == ["第 1 镜缺少配音、字幕"]
    fast_rows = client.get("/api/projects/page?include_preflight=false").raise_for_status().json()["projects"]
    fast_row = next(row for row in fast_rows if row["id"] == listed_project.id)
    assert fast_row["cover_thumbnail_url"] == listed["cover_thumbnail_url"]
    thumb = client.get(listed["cover_thumbnail_url"]).raise_for_status()
    assert thumb.headers["content-type"] == "image/jpeg"
    with Image.open(io.BytesIO(thumb.content)) as image:
        assert image.height == 288 and image.width == 162
    assert client.get(listed["cover_thumbnail_url"], headers={"If-None-Match": thumb.headers["etag"]}).status_code == 304
    original_cover = client.get(listed["cover_thumbnail_url"].removesuffix("&thumbnail=true")).raise_for_status()
    assert original_cover.content == cover_path.read_bytes() and original_cover.headers["etag"] != thumb.headers["etag"]
    asset.rename(fixtures / "moved-image.png")
    cover_path.rename(cover_path.with_name("moved-cover.png"))
    listed = listed_row()
    assert listed["img_done"] == 0
    assert not listed["cover_thumbnail_url"]
    assert listed["export_blockers"] == ["第 1 镜缺少图片、配音、字幕", "选作首帧的封面已丢失，请重新选择或关闭首帧"]
    captured_cover = fixtures / "source" / "captured.jpg"
    captured_cover.parent.mkdir(exist_ok=True)
    Image.new("RGB", (120, 80), "#8b5344").save(captured_cover)
    listed_project.intake_info = {"cover_local_path": str(captured_cover)}
    server.store.save(listed_project)
    assert "captured.jpg" in listed_row()["cover_thumbnail_url"]
    selected_cover = cover_path.with_name("selected-cover.png")
    Image.new("RGB", (320, 480), "#56797e").save(selected_cover)
    server.store.set_setting("studio_cover:" + listed_project.id, {
        "active": "selected", "first_frame": False, "history": [{"id": "selected", "path": str(selected_cover)}],
    })
    chosen_url = listed_row()["cover_thumbnail_url"]
    assert "selected-cover.png" in chosen_url
    stat = selected_cover.stat()
    os.utime(selected_cover, ns=(stat.st_atime_ns, stat.st_mtime_ns + 100_000_000))
    assert listed_row()["cover_thumbnail_url"] != chosen_url
    description = "这是从原视频抓取出来的一段用于核对首页展示的简介。"
    listed_project.title = "新项目名称"
    listed_project.intake_info["description"] = description
    listed_project.video_description = "这是当前项目的发布简介"
    server.store.save(listed_project)
    listed = listed_row()
    assert listed["title"] == "新项目名称"
    assert listed["source_description_preview"] == description[:20] + "…"
    print("PASS: project list keeps export preflight and rechecks moved files on refresh")
    assert client.get("/api/projects", headers={"Origin": "https://audit.example"}).status_code == 403
    assert client.get("/api/projects", headers={"Host": "audit.example"}).status_code == 403
    p = create(client, {"title": "Dimensions"})
    uri = f"/api/projects/{p['id']}"
    assert client.put(uri, json={"width": "invalid"}).status_code == 400
    assert client.get(uri).json()["project"]["width"] == p["width"]
    assert client.get("/api/projects").status_code == 200
    assert client.put(uri, json={"book_name": "new", "updated": p["updated"]}).status_code == 200
    assert client.put(uri, json={"book_name": "stale", "updated": p["updated"]}).status_code == 409
    stale = server.store.load(p["id"])
    client.put(uri, json={"book_name": "latest"}).raise_for_status()
    try:
        server.store.save(stale)
    except server.bridge.ProjectConflict:
        pass
    else:
        raise AssertionError("工作任务用旧快照覆盖了新提交")
    print("PASS: schema validation, local boundary, optimistic write")

    # Config and legacy comment routes see the same persisted rows.
    template = client.post("/api/comment-guide/templates", json={"name": "测试模板", "content": "本地模板"}).raise_for_status().json()["template"]
    template_uri = f"/api/comment-guide/templates/{template['id']}"
    assert client.put(template_uri, json={"name": "已更新"}).raise_for_status().json()["template"]["name"] == "已更新"
    assert client.delete(template_uri).status_code == 200
    assert client.put("/api/settings/jianying-presets", json={"presets": []}).json()["presets"] == []
    fresh = client.get("/api/settings").json()
    assert not fresh["intake_config"]["has_hhm_key"]
    profiles = []
    for name in ("first", "second"):
        profiles.append(client.post("/api/providers", json={
            "name": name, "kinds": ["llm"], "model": name + "-1", "enabled_models": [name + "-1", name + "-2"],
            "base_url": "http://127.0.0.1:9999/v1",
        }).raise_for_status().json()["profile"])
    client.put("/api/settings", json={"llm_provider_id": profiles[0]["id"], "llm_model": "first-2"}).raise_for_status()
    assert server.get_profile("llm")["model"] == "first-2"
    spec = profiles[1]["id"] + "::second-2"
    client.put(uri, json={"llm_profile_id": spec}).raise_for_status()
    assert client.get(uri).json()["project"]["llm_profile_id"] == spec
    assert server._get_project_llm_profile(server.store.load(p["id"]))["model"] == "second-2"
    role_models = {"copy": spec, "storyboard": profiles[1]["id"] + "::second-1",
                   "calibration": profiles[0]["id"] + "::first-1"}
    client.put("/api/settings", json={
        "storyboard_llm_provider_id": profiles[0]["id"], "storyboard_llm_model": "first-2",
    }).raise_for_status()
    per_project = create(client, {"llm_models": role_models})
    models_uri = f"/api/projects/{per_project['id']}"
    assert client.get(models_uri).json()["project"]["llm_models"] == role_models
    selected = server.store.load(per_project["id"])
    assert server._get_project_llm_profile(selected, role="copy")["model"] == "second-2"
    assert server._get_project_llm_profile(selected, role="storyboard")["model"] == "second-1"
    assert server._subtitle_llm_profile(project=selected)["model"] == "first-1"
    assert client.put(models_uri, json={"llm_models": {"storyboard": "unregistered"}}).status_code == 400
    with_system = client.put(models_uri, json={"llm_models": {"storyboard": ""}}).raise_for_status().json()["project"]
    assert with_system["llm_models"] == {**role_models, "storyboard": ""}
    assert server._get_project_llm_profile(selected, role="storyboard")["model"] == "first-2"
    client.put("/api/settings", json={"storyboard_llm_provider_id": "", "storyboard_llm_model": ""}).raise_for_status()
    print("PASS: preferences, templates, project and default model resolution")

    # Batch metadata fetches are independent. Editing a project during provider work preserves the edit.
    release_fetch = threading.Event()

    async def batch_fetch(_store, url, *args, **kwargs):
        assert await asyncio.to_thread(release_fetch.wait, 6)
        return {"title": "抓取结果 " + url.rsplit("/", 1)[-1],
                "description": "视频简介", "tags": ["图书"], "video_url": "https://sample.example/media"}

    with patch.object(server, "extract_video_via_hhm", batch_fetch):
        batch = client.post("/api/projects/batch-intake", json={"links":
            "一条分享文案 https://sample.example/one\n\n无链接\nhttps://sample.example/two\n"
            "https://sample.example/three\nhttps://sample.example/four"}).raise_for_status().json()["rows"]
        assert [row["line"] for row in batch] == [1, 3, 4, 5, 6]
        assert "error" in batch[1] and "project_id" not in batch[1]
        valid = [row for row in batch if "project_id" in row]
        assert len({row["project_id"] for row in valid}) == 4
        assert [row["status"] for row in valid] == ["running", "running", "running", "queued"]
        project_path = "/api/projects/" + valid[0]["project_id"]
        client.put(project_path, json={"title": "手工改名", "working_text": "手工编写"}).raise_for_status()
        changed_path = "/api/projects/" + valid[1]["project_id"]
        client.put(changed_path, json={"source_url": "https://sample.example/replacement"}).raise_for_status()
        release_fetch.set()
        jobs = []
        for row in valid:
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                job = client.get("/api/tasks/" + row["task_id"]).raise_for_status().json()
                if job["status"] not in ("queued", "running", "cancelling"):
                    jobs.append(job)
                    break
                time.sleep(.02)
        assert [job["status"] for job in jobs] == ["succeeded", "failed", "succeeded", "succeeded"]
        assert "视频链接已更换" in jobs[1]["error"]
        assert client.get(changed_path).json()["project"]["intake"] == {}
        updated = client.get(project_path).json()["project"]
        assert updated["title"] == "手工改名" and updated["working_text"] == "手工编写"
        assert updated["intake"]["description"] == "视频简介" and updated["intake"]["tags"] == ["图书"]
        assert jobs[-1]["result"]["project"]["title"] == "抓取结果 four"
        assert not jobs[-1]["result"]["project"]["original_text"]
    print("PASS: batch creates separate projects, queues overflow, collects metadata, and preserves concurrent edits")

    source = "https://sample.example/first-confirm"
    first_intake = create(client, {"source_url": source,
        "intake_info": {"share_url": source, "pending_transcript": "这是首次待确认的转写文案。"}})
    first_intake_url = f"/api/projects/{first_intake['id']}"
    assert client.post(first_intake_url + "/copy-library/send", json={"updated": first_intake["updated"]}).status_code == 409
    assert client.post(first_intake_url + "/intake/apply", json={"updated": "older"}).status_code == 409
    accepted = client.post(first_intake_url + "/intake/apply", json={"updated": first_intake["updated"]}).raise_for_status().json()["project"]
    assert accepted["source_text"] == accepted["draft_text"] == "这是首次待确认的转写文案。"
    sent = client.post(first_intake_url + "/copy-library/send", json={"updated": accepted["updated"]}).raise_for_status().json()
    library_copy = client.get(f"/api/projects/{sent['document_id']}").raise_for_status().json()["project"]
    assert library_copy["source_text"] == accepted["source_text"]
    print("PASS: first transcription requires explicit adoption and carries its source into book recreation")

    # New link uses new metadata and existing draft waits for confirmation.
    project = create(client, {"original_text": "旧原文", "working_text": "人工工作稿", "shots": [{"text": "人工工作稿"}]})
    uri = f"/api/projects/{project['id']}"
    fetched = []

    async def fake_fetch(_store, url, *args, **kwargs):
        fetched.append(url)
        return {"title": url, "video_url": "https://local-fixture.example/media"}

    async def fake_asr(*args, **kwargs):
        return {"text": "新识别文案"}

    with patch.object(server, "extract_video_via_hhm", fake_fetch), patch.object(server, "transcribe_via_doubao_asr", fake_asr):
        for link in ("https://sample.example/old", "https://sample.example/new"):
            job = result(client, client.post(uri + "/intake", json={"video_url": link, "asr_engine": "doubao"}))
            saved = job["result"]["project"]
            assert saved["working_text"] == "人工工作稿" and saved["original_text"] == "旧原文"
            assert saved["intake"]["pending_transcript"] == "新识别文案" and saved["intake"]["share_url"] == link
        assert fetched == ["https://sample.example/old", "https://sample.example/new"]
    applied = client.post(uri + "/intake/apply").raise_for_status().json()["project"]
    assert applied["original_text"] == "新识别文案" and applied["working_text"] == "人工工作稿"
    old_id = applied["shots"][0]["id"]
    assert client.post(uri + "/shots/split", json={"mode": "paragraph"}).status_code == 409
    changed = client.put(uri, json={"working_text": "分镜候选文案。"}).raise_for_status().json()["project"]
    client.post(uri + "/copy/confirm", json={"updated": changed["updated"], "similarity": 42}).raise_for_status()
    planned = result(client, client.post(uri + "/shots/split", json={"mode": "paragraph", "text": "分镜候选文案。"}))
    assert client.get(uri).json()["project"]["shots"][0]["id"] == old_id
    current = client.post(uri + "/shots/apply-split", json={"task_id": planned["id"]}).raise_for_status().json()["project"]
    assert current["shots"][0]["id"] != old_id
    require_current_storyboard(server.store.load(project["id"]))
    current["draft_text"] = "稍后修改的稿件"
    changed = client.put(uri, json=current).raise_for_status().json()["project"]
    assert changed["storyboard_text_hash"] == current["storyboard_text_hash"]
    print("PASS: intake candidates, split confirmation, legacy paragraph contract")

    # Prior image/audio can be read from a new store only through an explicit copy.
    imported = client.post("/api/projects/import-copy", json={"project_path": str(sample_manifest)}).raise_for_status().json()["project"]
    uri = f"/api/projects/{imported['id']}"
    assert Path(imported["shots"][0]["image"]).is_relative_to(server.store.root)
    assert client.get(imported["shots"][0]["image_url"]).status_code == 200
    assert client.get("/api/media", params={"path": str(sample_wav)}).status_code == 404
    export = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "drafts")}))
    latest = client.get(uri).raise_for_status().json()["project"]["latest_export"]
    assert latest == {"path": export["result"]["export_path"], "exists": True, "stale": False}
    out = Path(latest["path"])
    assert (out / "draft_content.json").is_file()
    assert imported["timeline_speed"] == 1 and all(shot["timeline_speed"] == 1 for shot in imported["shots"])
    assert client.put(uri, json={"timeline_speed": 1.03}).status_code == 400
    first_shot = imported["shots"][0]
    shot_uri = f"{uri}/shots/{first_shot['id']}"
    assert client.put(shot_uri, json={"timeline_speed": 0}).status_code == 400
    client.put(shot_uri, json={"timeline_speed": 0.90}).raise_for_status()
    adjusted = client.put(uri, json={"timeline_speed": 1.25, "person_name": "片头", "bgm_mode": "auto_reference"}).raise_for_status().json()["project"]
    assert adjusted["latest_export"]["stale"] and adjusted["shots"][0]["timeline_speed"] == 0.90
    sped_job = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "speed-draft")}))
    sped_path = Path(sped_job["result"]["export_path"]) / "draft_content.json"
    sped = json.loads(sped_path.read_text(encoding="utf-8"))
    sped_tracks = {track["name"]: track["segments"] for track in sped["tracks"]}
    expected_lengths = [round(shot["duration_us"] / (1.25 * shot["timeline_speed"])) for shot in adjusted["shots"]]
    assert sped["duration"] == sum(expected_lengths)
    assert [segment["target_timerange"]["duration"] for segment in sped_tracks["配音"]] == expected_lengths
    assert [segment["source_timerange"]["duration"] for segment in sped_tracks["配音"]] == [
        shot["duration_us"] for shot in adjusted["shots"]
    ]
    assert abs(sped_tracks["配音"][0]["speed"] - 1.125) < 0.00001
    assert sped_tracks["配音"][0]["is_tone_modify"] is False
    assert sum(segment["target_timerange"]["duration"] for segment in sped_tracks["画面"]) == sped["duration"]
    assert sped_tracks["背景音乐"][0]["target_timerange"]["duration"] == sped["duration"]
    assert abs(sped_tracks["背景音乐"][0]["speed"] - 1.25) < 0.00001
    assert sped_tracks["开场人物名称"][0]["target_timerange"]["duration"] == round(2_000_000 / 1.125)
    subtitle_end = sped_tracks["字幕"][-1]["target_timerange"]
    assert subtitle_end["start"] + subtitle_end["duration"] <= sped["duration"]
    after_speed = client.get(uri).raise_for_status().json()["project"]
    assert after_speed["shots"][0]["subtitles"] == first_shot["subtitles"]
    assert after_speed["shots"][0]["audio"] == first_shot["audio"]
    from app.draft import frame_boundary

    mixed = server.store.load(imported["id"])
    mixed.shots.append(replace(mixed.shots[0], id=server.uid(), timeline_speed=1.0))
    mixed_draft = server.build_draft(mixed, root / "mixed-speed")
    mixed_content = json.loads((Path(mixed_draft["path"]) / "draft_content.json").read_text(encoding="utf-8"))
    mixed_tracks = {track["name"]: track["segments"] for track in mixed_content["tracks"]}
    first_duration = expected_lengths[0]
    second_duration = round(mixed.shots[-1].duration_us / 1.25)
    assert mixed_tracks["配音"][-1]["target_timerange"] == {"start": first_duration, "duration": second_duration}
    assert mixed_tracks["画面"][-1]["target_timerange"]["start"] == frame_boundary(first_duration, mixed.fps)
    first_cue = server.layout_subtitles(mixed, mixed.shots[-1].subtitles)[0]
    second_caption_start = frame_boundary(first_duration + round(first_cue["start_us"] / 1.25), mixed.fps)
    assert any(segment["target_timerange"]["start"] == second_caption_start for segment in mixed_tracks["字幕"])
    client.put(shot_uri, json={"timeline_speed": 1}).raise_for_status()
    client.put(uri, json={"timeline_speed": 1}).raise_for_status()
    print("PASS: whole-project and shot speed share narration, image, subtitle, title and music timing")
    client.put(uri, json={"bgm_mode": "auto_reference", "bgm_volume": 0}).raise_for_status()
    failed = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "zero-bgm")}), "failed")
    assert "配乐增益为 0" in failed["error"] and not (root / "zero-bgm").exists()
    print("PASS: source copy, managed media, draft export and BGM preflight")

    # Disabling BGM ignores its missing legacy file without destroying the setting.
    legacy_bgm = str(server.store.root / "missing-old-bgm.wav")
    client.put(uri, json={"bgm_mode": "none", "bgm": legacy_bgm}).raise_for_status()
    result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "no-bgm")}))
    reread = client.get(uri).raise_for_status().json()["project"]
    assert reread["bgm"] == legacy_bgm and not reread["latest_export"]["stale"]
    print("PASS: disabled legacy BGM does not block export or erase its setting")

    # Global cues intersect the actual shot timeline, including cross-cut cues.
    timeline = create(client, {"shots": [
        {"text": "第一镜", "duration_us": 2_000_000},
        {"text": "第二镜", "duration_us": 3_000_000},
        {"text": "空白镜", "duration_us": 1_000_000, "subtitles": [{"text": "旧字幕", "start_us": 0, "end_us": 1_000_000}]},
    ]})
    cue_rows = [{"text": "跨镜字幕", "start_us": 1_500_000, "end_us": 2_500_000},
                {"text": "第二镜字幕", "start_us": 3_000_000, "end_us": 4_000_000}]
    response = client.post("/api/tools/subtitle/match-project", data={"project_id": timeline["id"], "cues": json.dumps(cue_rows)})
    aligned = response.raise_for_status().json()["project"]
    assert [(c["start_us"], c["end_us"]) for c in aligned["shots"][0]["subtitles"]] == [(1_500_000, 2_000_000)]
    assert [(c["start_us"], c["end_us"]) for c in aligned["shots"][1]["subtitles"]] == [(0, 500_000), (1_000_000, 2_000_000)]
    assert aligned["shots"][2]["subtitles"] == []
    response = client.post("/api/tools/subtitle/match-project", data={"project_id": timeline["id"], "cues": json.dumps([{ "text": "超时", "start_us": 5_000_000, "end_us": 7_000_000}])})
    assert response.status_code == 400
    assert client.get(f"/api/projects/{timeline['id']}").json()["project"]["updated"] == aligned["updated"]
    print("PASS: timeline intersections, relative timestamps, stale cue removal and atomic rejection")

    # Audio beyond the final cue is retained by project matching.
    matched = create(client, {"title": "Audio duration"})
    with wave.open(str(sample_wav), "rb") as wav:
        true_duration = round(wav.getnframes() * 1e6 / wav.getframerate())
    with sample_wav.open("rb") as audio:
        response = client.post("/api/tools/subtitle/match-project", files={"file": ("sample.wav", audio, "audio/wav")},
                               data={"project_id": matched["id"], "cues": json.dumps([
                                   {"start_us": 125_000, "end_us": 2_350_000, "text": "时间测试"}
                               ])})
    shot = response.raise_for_status().json()["project"]["shots"][0]
    assert shot["duration_us"] == true_duration and shot["subtitles"][0]["start_us"] == 125_000
    print("PASS: imported audio length and edited cue")

    # Confirmation applies edited text and preserves the previously referenced file.
    reference = response.json()["project"]
    previous_audio = Path(reference["shots"][0]["audio"])
    upload = server.store.root / "uploads" / "alignment.wav"
    shutil.copy2(sample_wav, upload)
    alignment_uri = f"/api/projects/{matched['id']}/audio/apply-alignment"
    row = {
        "index": 0, "start_us": 0, "end_us": true_duration,
        "start": 0, "end": round(true_duration / 1e6, 2),
        "matched_text": "旧识别", "subtitle_text": "用户手工改字",
        "cues": [{"start_us": 0, "end_us": 2_000_000, "text": "旧识别"}],
    }
    request = {"session_id": str(upload), "alignments": [row], "project_updated": reference["updated"]}
    applied = result(client, client.post(alignment_uri, json=request))["result"]["project"]["shots"][0]
    assert applied["subtitles"][0]["text"] == "用户手工改字"
    assert applied["audio_source"] == "whisper_local" and isinstance(applied["audio_match_percent"], int)
    assert applied["duration_us"] == true_duration
    assert previous_audio.is_file() and Path(applied["audio"]) != previous_audio
    assert client.post(alignment_uri, json=request).status_code == 409
    print("PASS: manual alignment edits, source version and non-destructive audio replacement")

    with sample_wav.open("rb") as audio:
        response = client.post(f"/api/projects/{matched['id']}/shots/{applied['id']}/upload-audio",
                               files={"file": ("sample.wav", audio, "audio/wav")}, data={"background": "true"})
    imported_task = result(client, response)
    assert imported_task["phases"] == ["audio_process", "write"]
    assert imported_task["result"]["project"]["shots"][0]["audio_source"] == "manual_upload"
    matched_task = result(client, client.post("/api/tools/subtitle/match-project", data={
        "project_id": matched["id"], "background": "true",
        "cues": json.dumps([{"start_us": 1000, "end_us": 200000, "text": "后台匹配字幕"}]),
    }))
    assert matched_task["phases"] == ["match", "write"]
    assert matched_task["result"]["project"]["shots"][0]["subtitles"][0]["text"] == "后台匹配字幕"
    print("PASS: audio import and subtitle matching expose real processing and write phases")

    # Both old and new alignment routes must reject invalid plans before slicing.
    before = server.store.load(matched["id"]).updated
    for bad in ({**row, "index": 9}, {**row, "end_us": true_duration + 1}, {**row, "start_us": -1}):
        invalid = client.post("/api/whisper/align-apply", json={
            "project_id": matched["id"], "src_path": str(upload), "plan": [bad],
        })
        assert invalid.status_code == 400, invalid.text
    assert server.store.load(matched["id"]).updated == before
    print("PASS: legacy alignment route validates indices and real media bounds")

    # A local provider double exposes the short TTS fallback without an API call.
    short = create(client, {"working_text": "一二三四五六七八九十。甲乙丙丁戊己庚辛壬癸。", "shots": [
        {"text": "一二三四五六七八九十。甲乙丙丁戊己庚辛壬癸。"}]})
    async def short_audio(*args, **kwargs):
        return {"path": str(upload), "duration_us": 100_000, "subtitles": [], "input_hash": "local-double"}
    with patch.object(server, "get_tts_profile", lambda *a: {}), patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "synthesize", short_audio):
        short_job = result(client, client.post(f"/api/projects/{short['id']}/audio/tts"))
    tts_shot = short_job["result"]["project"]["shots"][0]
    assert tts_shot["audio_source"] == "tts" and "audio_match_percent" not in tts_shot
    assert short_job["phases"] == ["prepare", "tts_render", "audio_process", "write"]
    assert short_job["work"] == {"completed": 1, "total": 1, "unit": "镜"}
    subtitles = tts_shot["subtitles"]
    assert all(0 <= c["start_us"] < c["end_us"] <= 100_000 for c in subtitles)
    assert subtitles[-1]["end_us"] == 100_000
    print("PASS: short TTS fallback stays within its declared duration (local double)")

    # Saved media remains linked until the user confirms adoption or generates new input.
    opened = client.get(f"/api/projects/{imported['id']}").raise_for_status().json()["project"]
    route = f"/api/projects/{opened['id']}"
    first = opened["shots"][0]
    assert client.put(f"{route}/shots/{first['id']}", json={"crop": [0, 1, 1, 0]}).status_code == 400
    stale = client.put(f"{route}/shots/{first['id']}", json={"image_prompt": "新提示词"}).raise_for_status().json()["project"]
    assert stale["stale_materials"][first["id"]] == ["image"] and stale["shots"][0]["image"] == first["image"]
    adopted = client.post(f"{route}/shots/{first['id']}/accept-material", json={"kind": "image", "updated": stale["updated"]}).raise_for_status().json()["project"]
    assert not adopted["stale_materials"]
    print("PASS: invalid crop rejected; keep and confirm existing assets after input change")

    # Exact timing for SRT-only work and preview resegmentation.
    gap_project = create(client, {"title": "SRT-only gaps"})
    original_cues = [{"text": "起始字幕", "start_us": 500_000, "end_us": 900_000},
                     {"text": "这是第二条稍微长一些的字幕", "start_us": 2_000_000, "end_us": 3_000_000}]
    response = client.post("/api/tools/subtitle/match-project", data={"project_id": gap_project["id"], "cues": json.dumps(original_cues)})
    gap_shots = response.raise_for_status().json()["project"]["shots"]
    assert gap_shots[0]["subtitles"][0]["start_us"] == 500_000
    assert gap_shots[1]["subtitles"][0]["start_us"] + gap_shots[0]["duration_us"] == 2_000_000
    resegmented = client.post("/api/tools/subtitle/resegment", json={"cues": original_cues, "max_chars": 6}).raise_for_status().json()["cues"]
    assert len(resegmented) > 2 and resegmented[0]["start_us"] == 500_000 and resegmented[-1]["end_us"] == 3_000_000
    print("PASS: SRT-only timeline gaps and separate resegmentation preview")

    # Read-only mirror recovery preserves malformed bytes before rewriting the snapshot.
    mirror = server.store.project_dir(server.store.load(gap_project["id"])) / "project.json"
    mirror.write_bytes(b"unfinished mirror\n")
    server.store.repair_project_mirrors()
    assert json.loads(mirror.read_text(encoding="utf-8"))["id"] == gap_project["id"]
    assert any(entry.read_bytes() == b"unfinished mirror\n" for entry in mirror.parent.glob("project.recovery-*.json"))
    prior_tasks = server.store.root / "isolated-task-journal"
    task_id = server.uid()
    server.atomic_json(prior_tasks / f"{task_id}.json", {"id": task_id, "created": server.now(), "status": "running"})
    journal = server.bridge.TaskManager(prior_tasks)
    journal.recover()
    assert journal.get(task_id)["status"] == "interrupted"
    print("PASS: preserve and reconcile a corrupt mirror; interrupted task is not retried")

    # A known cover image exercises the local first-frame export with no provider request.
    working = client.get(route).raise_for_status().json()["project"]
    cover = server.store.project_dir(server.store.load(working["id"])) / "cover" / "cover.png"
    cover.parent.mkdir(exist_ok=True)
    shutil.copy2(working["shots"][0]["image"], cover)
    opener = client.put(route + "/cover/selection", json={"first_frame": True, "updated": working["updated"]}).raise_for_status().json()["project"]
    assert opener["cover_first_frame"] and opener["cover_history"][0]["id"] == "legacy"
    exported = result(client, client.post(route + "/export/jianying", json={"draft_root": str(root / "first-frame")}))["result"]
    assert exported["project"]["latest_export"]["stale"] is False
    content = json.loads((Path(exported["export_path"]) / "draft_content.json").read_text(encoding="utf-8"))
    segments = next(track["segments"] for track in content["tracks"] if track["name"] == "画面")
    assert len(segments) == 2 and segments[0]["target_timerange"] == {"start": 0, "duration": round(1e6 / opener["fps"])}
    captions = next(track["segments"] for track in content["tracks"] if track["name"] == "字幕")
    assert captions and all(cue["target_timerange"]["start"] >= segments[0]["target_timerange"]["duration"]
                            for cue in captions)
    assert content["duration"] == true_duration
    with patch.object(server, "compose_frame", wraps=server.compose_frame) as compose:
        titled = client.post(route + "/preview-frame", json={"title_template_version": 1, "hook_title_enabled": True, "hook_title": "字幕标题实测"})
        untitled = client.post(route + "/preview-frame", json={"title_template_version": 1, "hook_title_enabled": False})
        assert compose.call_count == 1
    assert titled.status_code == untitled.status_code == 200 and titled.content != untitled.content
    print("PASS: optional first frame with preserved audio duration, shared title preview")

    # A concurrent edit must survive generated output. The output remains adoptable by stable shot ID.
    invoked = threading.Event()
    release = threading.Event()
    before_race = client.get(route).raise_for_status().json()["project"]
    image_path = Path(before_race["shots"][0]["image"])

    async def delayed_image(_api, _prompt, _negative, _ratio, _resolution, directory, _scope, **kwargs):
        invoked.set()
        assert await asyncio.to_thread(release.wait, 5)
        path = Path(directory) / "conflict-candidate.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, path)
        return {"path": str(path), "input_hash": "fixture", "size": [800, 1408]}

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "image", delayed_image):
        queued = client.post(f"{route}/shots/{first['id']}/image", json={"image_prompt": "需要版本校验的提示词"})
        assert invoked.wait(5)
        assert client.delete(route).status_code == 409
        client.put(route, json={"book_name": "等待任务时修改", "updated": before_race["updated"]}).raise_for_status()
        client.put(f"{route}/shots/{first['id']}", json={"image_prompt": "后来手动编辑的画面提示词"}).raise_for_status()
        release.set()
        conflict = result(client, queued)
        assert conflict["unadopted"] and conflict["result"]["retained"] == [1]
    fresh = client.get(route).raise_for_status().json()["project"]
    assert fresh["book_name"] == "等待任务时修改" and fresh["shots"][0]["image"] == str(image_path)
    [option] = client.get(route + "/unadopted-media").raise_for_status().json()["items"]
    chosen = client.post(route + "/unadopted-media", json={**option, "updated": fresh["updated"]}).raise_for_status().json()["project"]
    assert chosen["book_name"] == fresh["book_name"] and chosen["shots"][0]["image"] == option["path"]
    print("PASS: concurrent user edit survives and generated media is explicitly adoptable")

    # Release one batch image after preview, apply audio while other images are running,
    # then allow the two queued single-shot requests to run together.
    text = ["清晨山间起雾。", "午后阳光洒下。", "傍晚人们回家。"]
    manuscript = "".join(text)
    concurrent = create(client, {"working_text": manuscript, "shots": [
        {"text": value, "image_prompt": f"山间风景{i}"} for i, value in enumerate(text, 1)
    ]})
    parallel_path = f"/api/projects/{concurrent['id']}"
    shot_ids = [shot["id"] for shot in concurrent["shots"]]
    started = threading.Event()
    open_first = threading.Event()
    open_rest = threading.Event()
    open_singles = [threading.Event(), threading.Event()]
    starts = []

    async def image_fixture(_api, prompt, _negative, _ratio, _resolution, directory, scope, *, force, **_):
        shot_id = scope.split("/")[-1]
        starts.append((shot_id, force))
        started.set()
        if force:
            gate = open_singles[shot_ids.index(shot_id)]
        else:
            gate = open_first if shot_id == shot_ids[0] else open_rest
        assert await asyncio.to_thread(gate.wait, 9), "生图替身等待超时"
        path = Path(directory) / f"{shot_id}-{force}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, path)
        return {"path": str(path), "input_hash": prompt, "size": [800, 1408]}

    async def recognition_fixture(*args, **kwargs):
        words = []
        for index, char in enumerate(manuscript):
            start = index * true_duration // len(manuscript)
            end = (index + 1) * true_duration // len(manuscript)
            words.append({"word": char, "start_us": start, "end_us": end})
        return {"text": manuscript, "duration_us": true_duration + 31, "words": words}

    def wait_until(condition):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(.025)
        raise AssertionError("等待条件超时")

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "image", image_fixture), patch.object(server, "transcribe_local_whisper_chunked", recognition_fixture):
        batch = client.post(parallel_path + "/shots/batch-images", json={"concurrency": 2})
        assert batch.json()["status"] == "running" and started.wait(5)
        single, second, cancelled = [
            client.post(f"{parallel_path}/shots/{shot_id}/image", json={}) for shot_id in shot_ids
        ]
        assert all(response.json()["status"] == "queued" for response in (single, second, cancelled))
        assert single.json()["task"]["waiting_for"] == [
            {"id": batch.json()["task_id"], "type": "images", "operation": "batch", "status": "running"},
        ]
        duplicate = client.post(f"{parallel_path}/shots/{shot_ids[0]}/image", json={})
        assert duplicate.json()["task_id"] == single.json()["task_id"]
        cancel_id = cancelled.json()["task_id"]
        assert client.post(f"/api/tasks/{cancel_id}/cancel").json()["status"] == "cancelled"
        assert [(task["operation"], task["status"]) for task in client.get(
            f"/api/tasks?active_project_id={concurrent['id']}").json()["tasks"]] == [
            ("batch", "running"), (shot_ids[0], "queued"), (shot_ids[1], "queued"),
        ]

        def preview():
            with sample_wav.open("rb") as audio:
                upload_response = client.post(parallel_path + "/audio/align-upload",
                                              files={"file": ("sample.wav", audio, "audio/wav")})
            assert upload_response.json()["status"] == "running"
            job = result(client, upload_response)
            output = job["result"]
            assert output["alignments"][-1]["end_us"] == true_duration
            archived = Path(output["src_path"]).resolve()
            expected_dir = server.store.project_dir(server.store.load(concurrent["id"])) / "audio" / "imported" / "full"
            assert archived.parent == expected_dir.resolve() and archived.name.endswith("_sample.wav")
            assert archived.read_bytes() == sample_wav.read_bytes()
            pending_url = parallel_path + "/audio/pending-alignment"
            with patch.object(server, "tasks", server.bridge.TaskManager(server.tasks._journal_dir)):
                recovered = client.get(pending_url).raise_for_status().json()["alignment"]
                assert recovered["task_id"] == job["id"] and recovered["alignments"] == output["alignments"]
                assert client.get(pending_url, params={"task_id": job["id"]}).json()["alignment"] == recovered
                other_path = f"/api/projects/{matched['id']}/audio/pending-alignment"
                assert client.get(other_path, params={"task_id": job["id"]}).json()["alignment"] is None
            unrelated = client.post(f"/api/projects/{matched['id']}/audio/apply-alignment", json={
                "session_id": str(archived), "alignments": output["alignments"],
            })
            assert unrelated.status_code == 400 and "此项目的原始音视频文件" in unrelated.text
            return {"session_id": output["src_path"], "preview_task_id": job["id"],
                    "project_updated": output["project_updated"],
                    "alignments": [{**row, "confirmed": True} for row in output["alignments"]]}

        alignment = preview()
        open_first.set()
        wait_until(lambda: server.store.load(concurrent["id"]).shots[0].image)
        running = client.get(f"/api/tasks/{batch.json()['task_id']}").json()
        assert running["status"] == "running"
        alignment_job = client.post(parallel_path + "/audio/apply-alignment", json=alignment)
        assert alignment_job.json()["status"] == "running", alignment_job.text
        applied_task = result(client, alignment_job)
        assert applied_task["phases"] == ["cut", "write"]
        assert applied_task["work"] == {"completed": 3, "total": 3, "unit": "镜"}
        applied_project = applied_task["result"]["project"]
        assert all(shot["audio"] and shot["subtitles"] for shot in applied_project["shots"])
        assert client.get(parallel_path + "/audio/pending-alignment").json()["alignment"] is None
        queue_rows = client.get("/api/tasks", params={"summary": "true"}).json()["tasks"]
        assert next(row for row in queue_rows if row["id"] == alignment["preview_task_id"])["alignment_pending"] is False
        assert applied_project["shots"][0]["image"]
        assert not any(force for _, force in starts)

        open_rest.set()
        assert result(client, batch)["result"]["generated"] == 3
        wait_until(lambda: all((shot_id, True) in starts for shot_id in shot_ids[:2]))
        for gate in open_singles:
            gate.set()
        assert result(client, single)["result"]["generated"] == 1
        assert result(client, second)["result"]["generated"] == 1
        final = client.get(parallel_path).raise_for_status().json()["project"]
        assert all(shot["image"] and shot["audio"] and shot["subtitles"] for shot in final["shots"])
        assert [shot_id for shot_id, force in starts if force] == shot_ids[:2]

        alignment = preview()
        client.put(f"{parallel_path}/shots/{shot_ids[1]}", json={"narration": "这里是修改过的镜头文案。"}).raise_for_status()
        assert client.get(parallel_path + "/audio/pending-alignment").json()["alignment"] is None
        assert client.post(parallel_path + "/audio/apply-alignment", json=alignment).status_code == 409
    print("PASS: live image writes and WAV alignment coexist, preview survives image writes, targeted FIFO/dedup/cancel and stale narration rejection")

    # Several images produced under a real prompt conflict are all saved for adoption.
    candidate_project = create(client, {"working_text": manuscript, "shots": [
        {"text": value, "image_prompt": f"原画面{i}"} for i, value in enumerate(text, 1)
    ]})
    candidate_route = f"/api/projects/{candidate_project['id']}"
    started.clear()
    release.clear()

    async def candidate_fixture(_api, prompt, _negative, _ratio, _resolution, directory, scope, **kwargs):
        started.set()
        assert await asyncio.to_thread(release.wait, 9)
        path = Path(directory) / f"{scope.split('/')[-1]}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, path)
        return {"path": str(path), "input_hash": prompt, "size": [800, 1408]}

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "image", candidate_fixture):
        batch_conflicts = client.post(candidate_route + "/shots/batch-images", json={"concurrency": 2})
        assert started.wait(5)
        for shot in candidate_project["shots"]:
            client.put(f"{candidate_route}/shots/{shot['id']}", json={"image_prompt": "后来改过的画面"}).raise_for_status()
        release.set()
        assert sorted(result(client, batch_conflicts)["result"]["retained"]) == [1, 2, 3]
    items = client.get(candidate_route + "/unadopted-media").raise_for_status().json()["items"]
    assert len(items) == 3
    current = client.get(candidate_route).json()["project"]
    body = {"updated": current["updated"], "items": [items[0], {**items[1], "path": "missing.png"}]}
    assert client.post(candidate_route + "/unadopted-media", json=body).status_code == 404
    assert client.get(candidate_route).json()["project"]["updated"] == current["updated"]
    adopted = client.post(candidate_route + "/unadopted-media", json={**body, "items": items}).raise_for_status().json()
    assert adopted["adopted"] == 3
    assert all(shot["image_history"] and shot["prompt"] == "后来改过的画面" for shot in adopted["project"]["shots"])
    assert client.get(candidate_route + "/unadopted-media").json()["items"] == []
    print("PASS: all conflict candidates retained and bulk adoption commits atomically")

    with sample_wav.open("rb") as audio:
        bgm = client.post(route + "/bgm", data={"updated": chosen["updated"]}, files={"file": ("existing.wav", audio, "audio/wav")})
    music = bgm.raise_for_status().json()["project"]
    assert music["bgm_mode"] == "custom" and client.get(server._media_url_for(music["bgm"])).status_code == 200
    muted = client.put(route, json={"bgm_mode": "none", "updated": music["updated"]}).raise_for_status().json()["project"]
    assert muted["bgm"] == music["bgm"]
    reused = client.put(route + "/bgm", json={"path": music["bgm"], "updated": muted["updated"]}).raise_for_status().json()["project"]
    assert reused["bgm_mode"] == "custom" and reused["bgm_options"][0]["path"] == music["bgm"]
    print("PASS: actual BGM file upload, preview and disabling without losing selection")

    # Verify the actual provider adapter payload without generating or fetching an image.
    provider = client.post("/api/providers", json={
        "name": "Offline cover fixture", "kinds": ["image", "llm"], "model": "cover-mock",
        "base_url": "https://cover-fixture.example/v1", "enabled_models": ["cover-mock", "unclassified"],
        "model_capabilities": {"cover-mock": ["image", "image_text"], "unclassified": []},
    }).raise_for_status().json()["profile"]
    assert provider["declared_models"]["unclassified"] == []
    prepared = client.put(route, json={"image_model": provider["id"] + "::cover-mock"}).raise_for_status().json()["project"]
    calls = []

    async def cover_transport(_api, method, endpoint, **kwargs):
        assert method == "POST" and endpoint == "images/generations"
        calls.append(kwargs["json"])
        return {"data": [{"b64_json": base64.b64encode(image_path.read_bytes()).decode("ascii")}]}

    async def suggest_fixture(_api, system, _copy, _scope):
        assert "我的手填主标题" in system and '"subtitle"' in system and '"title"' not in system
        assert "黑白高反差纪实摄影" in system and "黑白纪实·金字" in system
        return '{"title":"意外返回的标题","subtitle":"封面副标题","scene":"山间插画"}'

    layout = {"layout_style": "黑白纪实·金字",
              "title_layout": {"direction": "vertical", "position": "custom", "left": 18, "top": 23},
              "subtitle_layout": {"direction": "horizontal", "position": "bottom-right"}}
    with patch.object(Secrets, "get", classmethod(lambda *_: "offline-fixture")), patch.object(server.API, "llm", suggest_fixture):
        suggestion = result(client, client.post(route + "/cover/suggest", json={
            "main_title": "我的手填主标题", "layout_style": layout["layout_style"],
        }))["result"]
        assert suggestion == {"subtitle": "封面副标题", "scene": "山间插画", "visual_prompt": "山间插画"}

    with patch.object(Secrets, "get", classmethod(lambda *_: "offline-fixture")), patch.object(server.API, "request", cover_transport):
        for title in ("测试主标题甲", "测试主标题乙"):
            cover_inputs = {"main_title": title, "subtitle": "封面副标题", "visual_prompt": "山间插画", "ratio": "9:16"}
            preview = client.post(route + "/cover/prompt-preview", json=cover_inputs).raise_for_status().json()
            if not calls:
                cover_inputs.update(layout)
                preview = client.post(route + "/cover/prompt-preview", json=cover_inputs).raise_for_status().json()
                prompt = preview["prompt"]
                assert "影像保持黑白" in prompt and "视觉质感参考" not in prompt and "当前项目画风" not in prompt
                assert "主标题排版要求：竖排，文字块左上角距画布左边约 18%、距画布上边约 23%" in prompt
                assert "副标题排版要求：横排，右下" in prompt
                invalid = {**cover_inputs, "title_layout": {**layout["title_layout"], "left": -1}}
                assert client.put(route + "/cover/draft", json=invalid).status_code == 400
                assert client.post(route + "/cover/prompt-preview", json=invalid).status_code == 400
                client.put(route + "/cover/draft", json=cover_inputs).raise_for_status()
                project = client.get(route).raise_for_status().json()["project"]
                assert all(project["cover_draft"][key] == value for key, value in layout.items())
                changed = {**cover_inputs, "subtitle_layout": {"position": "top-left"}, "preview_signature": preview["signature"]}
                assert "重新查看" in result(client, client.post(route + "/cover/generate", json=changed), "failed")["error"]
            response = result(client, client.post(route + "/cover/generate", json={**cover_inputs, "preview_signature": preview["signature"]}))
            assert title == response["result"]["project"]["cover_config"]["main_title"].replace("\n", "")
            assert preview["prompt"] == calls[-1]["prompt"] == response["result"]["prompt"]
    assert len(calls) == 2 and all("封面副标题" in call["prompt"] and "画面中不要出现任何可读文字" not in call["prompt"] for call in calls)
    state = client.get(route).raise_for_status().json()["project"]
    assert len(state["cover_history"]) >= 3
    previous_cover = state["cover_history"][-2]
    restored = client.put(route + "/cover/selection", json={"cover_id": previous_cover["id"], "updated": state["updated"]}).raise_for_status().json()["project"]
    assert restored["cover_id"] == previous_cover["id"] and restored["cover_image"] == previous_cover["path"]
    assert len(restored["cover_history"]) == len(state["cover_history"])
    assert all(restored["cover_config"][key] == value for key, value in layout.items())
    print("PASS: cover theme, independent title layouts, draft and history restoration (local fixture)")

    invoked.clear()
    release.clear()
    with patch.object(server.CoverImageAPI, "__init__", lambda *a, **k: None), patch.object(server.CoverImageAPI, "image", delayed_image):
        queued = client.post(route + "/cover/generate", json={"main_title": "封面并发候选", "ratio": "9:16"})
        assert invoked.wait(5)
        edit = client.put(route, json={"book_name": "等待封面时修改", "updated": restored["updated"]}).raise_for_status().json()["project"]
        release.set()
        assert result(client, queued, "failed")["unadopted"]
    options = client.get(route + "/unadopted-media").raise_for_status().json()["items"]
    [cover_option] = [entry for entry in options if entry["kind"] == "cover"]
    latest = client.post(route + "/unadopted-media", json={**cover_option, "updated": edit["updated"]}).raise_for_status().json()["project"]
    assert latest["cover_image"] == cover_option["path"] and latest["book_name"] == "等待封面时修改"
    print("PASS: concurrent cover result retained and explicitly adopted without replacing edits")

    # A blank lane used to reserve the whole project and block unrelated tasks.
    invoked.clear()
    release.clear()
    image_invoked = threading.Event()
    image_release = threading.Event()

    async def parallel_shot_image(_api, _prompt, _negative, _ratio, _resolution, directory, _scope, **kwargs):
        image_invoked.set()
        assert await asyncio.to_thread(image_release.wait, 8)
        path = Path(directory) / "parallel-shot.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, path)
        return {"path": str(path), "input_hash": "parallel-shot"}

    with patch.object(server.API, "__init__", lambda *a, **k: None), \
         patch.object(server.API, "image", parallel_shot_image), patch.object(server.CoverImageAPI, "image", delayed_image):
        before_parallel = client.get(route).raise_for_status().json()["project"]
        shot_id = before_parallel["shots"][0]["id"]
        cover_job = client.post(route + "/cover/generate", json={"main_title": "并行封面"}).raise_for_status()
        assert cover_job.json()["status"] == "running" and invoked.wait(4)
        second_cover = client.post(route + "/cover/generate", json={
            "main_title": "下一张封面", "duplicate_policy": "wait",
        }).raise_for_status()
        assert second_cover.json()["status"] == "queued"
        assert [block["type"] for block in second_cover.json()["task"]["waiting_for"]] == ["cover_generate"]
        picture_job = client.post(route + f"/shots/{shot_id}/image", json={}).raise_for_status()
        assert picture_job.json()["status"] == "running" and image_invoked.wait(4)
        aligned_job = client.post(route + "/audio/apply-alignment", json={
            "session_id": str(upload), "project_updated": before_parallel["updated"],
            "alignments": [{"index": 0, "start_us": 0, "end_us": true_duration, "subtitle_text": "并行确认录音。"}],
        }).raise_for_status()
        assert aligned_job.json()["status"] == "running"
        recording = result(client, aligned_job)["result"]["project"]["shots"][0]
        assert recording["audio"] != before_parallel["shots"][0]["audio"]
        confirmed = client.get(route).raise_for_status().json()["project"]
        client.post(route + "/copy/confirm", json={"updated": confirmed["updated"]}).raise_for_status()
        proposed = result(client, client.post(route + "/shots/split", json={"mode": "paragraph"}))
        assert proposed["result"]["split_candidate"]["shots"]
        assert client.get(f"/api/tasks/{picture_job.json()['task_id']}").json()["status"] == "running"
        assert client.get(f"/api/tasks/{cover_job.json()['task_id']}").json()["status"] == "running"
        image_release.set()
        picture = result(client, picture_job)["result"]["project"]["shots"][0]
        assert picture["image"].endswith("parallel-shot.png") and picture["audio"] == recording["audio"]
        release.set()
        finished = result(client, cover_job)["result"]["project"]
        assert finished["cover_config"]["main_title"] == "并行封面"
        assert finished["shots"][0]["image"] == picture["image"] and finished["shots"][0]["audio"] == recording["audio"]
        result(client, second_cover)
        applied = client.post(route + "/shots/apply-split", json={"task_id": proposed["id"]}).raise_for_status().json()["project"]
        assert applied["cover_config"]["main_title"] == "下一张封面"
        assert applied["shots"][0]["id"] != shot_id
    print("PASS: splitting, cover generation and shot images run independently; split applies after both image writes")

    # Versioned prompt history is linked to the real task and the modified text remains a candidate.
    client.put("/api/prompts/37", json={"raw_text": "测试版本一"}).raise_for_status()
    client.put("/api/prompts/37", json={"raw_text": "测试版本二"}).raise_for_status()
    versions = client.get("/api/prompts/37/versions").raise_for_status().json()["versions"]
    assert [row["data"]["raw_text"] for row in versions[:2]] == ["测试版本二", "测试版本一"]
    draft = create(client, {"working_text": "《测试书》出版于 1998 年。", "book_name": "测试书"})
    copy_route = f"/api/projects/{draft['id']}"

    async def copy_fixture(_api, system, user, _scope):
        assert system.startswith("测试版本二") and user == draft["working_text"]
        return "---整理后的完整文案---\n《测试书》出版于 1989 年。"

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", copy_fixture):
        job = result(client, client.post(copy_route + "/copy/check"))
    assert job["prompt_versions"] == [{"kind": "prompt", "id": "37", "version": versions[0]["version"]}]
    assert any("1989" in flag for flag in job["result"]["copy_candidate"]["flags"])
    assert client.get(copy_route).json()["project"]["working_text"] == draft["working_text"]
    applied = client.post(copy_route + "/copy/apply", json={"task_id": job["id"]}).raise_for_status().json()["project"]
    assert "1989" in applied["working_text"]
    print("PASS: template versions match task provenance, numeric changes flagged, draft adoption explicit")

    check_project = create(client, {"original_text": "原稿正文。", "working_text": "人工工作稿。",
                                    "book_name": "旧书", "category": "general"})
    check_route = f"/api/projects/{check_project['id']}"

    async def copy_guard_fixture(_api, system, user, _scope):
        if user == "人工工作稿。":
            return "这里只返回检查说明。"
        assert user == "原稿正文。"
        return "二创候选稿。"

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", copy_guard_fixture):
        malformed = result(client, client.post(check_route + "/copy/check"))
        assert malformed["result"] == {"copy_review_raw": "这里只返回检查说明。"}
        assert client.post(check_route + "/copy/apply", json={"task_id": malformed["id"]}).status_code == 409
        rewrite = result(client, client.post(check_route + "/copy/rewrite"))
        assert rewrite["result"]["copy_candidate"]["source_label"] == "原稿"
        for edited, restored in [({"book_name": "新书"}, {"book_name": "旧书"}),
                                 ({"category": "person"}, {"category": check_project["category"]})]:
            client.put(check_route, json=edited).raise_for_status()
            assert client.post(check_route + "/copy/apply", json={"task_id": rewrite["id"]}).status_code == 409
            client.put(check_route, json=restored).raise_for_status()
        current = client.get(check_route).json()["project"]
        assert current["working_text"] == "人工工作稿。"
        client.put("/api/prompts/12", json={"raw_text": "变更后的改写系统词"}).raise_for_status()
        assert client.post(check_route + "/copy/apply", json={"task_id": rewrite["id"]}).status_code == 409
    print("PASS: malformed check remains read-only and stale copy candidates fail after book, category or prompt edits")

    title_project = create(client, {"working_text": "旧的口播稿。", "hook_title": "手填旧标题",
                                    "person_name": "旧人物", "disclaimer_text": "独立免责声明"})
    title_route = f"/api/projects/{title_project['id']}"
    titles_route = title_route + "/video-titles"

    def keep_video_titles(project):
        return client.post(titles_route + "/apply", json={
            "updated": project["updated"], "keep_current": True,
        }).raise_for_status().json()["project"]

    assert title_project["video_titles_stale"]
    kept = keep_video_titles(title_project)
    assert not kept["video_titles_stale"] and kept["hook_title"] == "手填旧标题"
    revised = client.put(title_route, json={"working_text": "新版正文。"}).raise_for_status().json()["project"]
    assert revised["video_titles_stale"] and revised["hook_title"] == "手填旧标题"
    title_calls = []

    async def title_fixture(_api, system, user, _scope):
        assert "两行钩子" in system
        title_calls.append(user)
        return '{"hook_lines":["新的第一行","新的第二行"],"person_name":""}'

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", title_fixture):
        proposed = result(client, client.post(titles_route))
        assert client.get(title_route).json()["project"]["hook_title"] == "手填旧标题"
        changed = client.put(title_route, json={"working_text": "再次修改的正文。"}).raise_for_status().json()["project"]
        assert client.post(titles_route + "/apply", json={
            "updated": changed["updated"], "task_id": proposed["id"],
        }).status_code == 409
        proposed_again = result(client, client.post(titles_route))
        assert title_calls == ["新版正文。", "再次修改的正文。"]
        updated = client.post(titles_route + "/apply", json={
            "updated": changed["updated"], "task_id": proposed_again["id"],
        }).raise_for_status().json()["project"]
    assert updated["hook_title"] == "新的第一行\n新的第二行"
    assert not updated["person_name"] and not updated["video_titles_stale"]
    assert updated["disclaimer_text"] == "独立免责声明" and not updated["shots"] and not updated["copy_review"]

    async def split_fixture(_api, system, user, _scope):
        assert "断点编号协议" in system
        return json.dumps([json.loads(user)["boundaries"][-1]["id"]])

    new_copy = client.put(title_route, json={"working_text": "拆镜使用另一份口播稿。"}).raise_for_status().json()["project"]
    client.post(title_route + "/copy/confirm", json={"updated": new_copy["updated"]}).raise_for_status()
    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", split_fixture):
        split = result(client, client.post(title_route + "/shots/split", json={"min_shots": 1}))
    after_split = split["result"]["project"]
    assert after_split["video_titles_stale"] and after_split["hook_title"] == updated["hook_title"]
    print("PASS: video titles work before splitting, keep manual text until adoption, and reject candidates from older copy")
    split_models = {"storyboard": profiles[1]["id"] + "::second-1"}
    client.put(title_route, json={"llm_models": split_models}).raise_for_status()
    model_requests = []

    def model_fixture(api, _store, config, _token, _progress):
        api.fixture_model = config["model"]

    async def fresh_split(api, system, user, scope):
        model_requests.append(api.fixture_model)
        return await split_fixture(api, system, user, scope)

    with patch.object(server, "cached_storyboard", side_effect=AssertionError("重新生成不得读取分镜缓存")), \
         patch.object(server.API, "__init__", model_fixture), patch.object(server.API, "llm", fresh_split):
        regenerated = result(client, client.post(title_route + "/shots/split", json={"regenerate": True, "min_shots": 1}))
    assert model_requests == ["second-1"]
    candidate = regenerated["result"]["split_candidate"]
    old_ids = [shot["id"] for shot in after_split["shots"]]
    new_ids = [shot["id"] for shot in candidate["shots"]]
    assert old_ids != new_ids
    assert [shot["id"] for shot in client.get(title_route).json()["project"]["shots"]] == old_ids
    adopted = client.post(title_route + "/shots/apply-split", json={"task_id": regenerated["id"]}).raise_for_status()
    assert [shot["id"] for shot in adopted.json()["project"]["shots"]] == new_ids
    print("PASS: AI resplit bypasses cache, uses the project role model, and preserves existing shots until adoption")

    opening = "他走进了书房。"
    sentence = "他把从集市带回来的旧书一本一本摆到木桌上。"
    compact_text = opening + sentence * 18
    compact_project = create(client, {"working_text": compact_text})
    compact_route = f"/api/projects/{compact_project['id']}"
    client.post(compact_route + "/copy/confirm", json={"updated": compact_project["updated"]}).raise_for_status()

    async def oversplit(_api, system, user, _scope):
        assert "全片目标" in system and "可以合并超过三句" in system
        return json.dumps([point["id"] for point in json.loads(user)["boundaries"]])

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", oversplit):
        compact_result = result(client, client.post(compact_route + "/shots/split", json={}))["result"]
    compact_shots = compact_result["project"]["shots"]
    assert compact_shots[0]["text"] == opening
    assert "".join(shot["text"] for shot in compact_shots) == compact_text
    assert len(compact_shots) <= server.storyboard_policy_for_text(compact_text, compact=True).max_shots
    assert all(server.content_char_count(shot["text"]) <= 80 for shot in compact_shots)
    print("PASS: automatic split merges excessive model breaks without altering the opening or narration")


    # Actual LLM adapter persists attempt hashes. Only its network edge is mocked.
    captions = [f"这是一段用来验证续作的第{i}镜。" for i in range(1, 15)]
    image_project = create(client, {"working_text": "".join(captions), "shots": [
        {"text": cap, "prompt": "手填画面词" if i == 0 else ""} for i, cap in enumerate(captions)
    ]})
    image_route = f"/api/projects/{image_project['id']}/shots"
    prompt_calls, picture_calls = [], []

    async def prompt_transport(_api, method, endpoint, **kwargs):
        assert method == "POST" and endpoint == "chat/completions"
        messages = kwargs["json"]["messages"]
        assert "防止图内乱码文字" in messages[0]["content"] and "desc_prompt" in messages[0]["content"]
        batch = json.loads(messages[1]["content"])
        prompt_calls.append([item["cap"] for item in batch])
        if len(prompt_calls) == 2:
            raise ValueError("模拟第二批补词明确失败")
        raw = json.dumps([{"id": item["id"], "desc_prompt": f"画面：{item['cap']}"} for item in batch], ensure_ascii=False)
        return {"choices": [{"message": {"content": raw}, "finish_reason": "stop"}]}

    async def offline_picture(_api, prompt, _negative, _ratio, _resolution, directory, scope, **kwargs):
        picture_calls.append(scope)
        path = Path(directory) / f"{scope.split('/')[-1]}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(image_path, path)
        return {"path": str(path), "input_hash": prompt, "size": [800, 1408]}

    with patch.object(Secrets, "get", classmethod(lambda cls, *args: "offline-fixture")), \
         patch.object(server.API, "request", prompt_transport), patch.object(server.API, "image", offline_picture):
        result(client, client.post(image_route + "/batch-images"), status="failed")
        partial = client.get(image_route.removesuffix("/shots")).json()["project"]["shots"]
        assert partial[0]["prompt"] == "手填画面词"
        assert all(shot["prompt"] for shot in partial[:13]) and not partial[13]["prompt"] and not picture_calls
        resumed = result(client, client.post(image_route + "/prompts"))
        assert resumed["result"]["prepared"] == 1
        assert prompt_calls == [captions[1:13], captions[13:], captions[13:]]
        completed = result(client, client.post(image_route + "/batch-images"))
        assert completed["result"]["generated"] == len(captions) == len(picture_calls)
        assert len(prompt_calls) == 3 and all(shot["image"] for shot in completed["result"]["project"]["shots"])

        cache_project = create(client, {"working_text": captions[0], "shots": [{"text": captions[0]}]})
        cache_route = f"/api/projects/{cache_project['id']}/shots"
        with patch.object(server, "_save_scoped_result", side_effect=OSError("模拟模型成功后写入中断")):
            result(client, client.post(cache_route + "/prompts"), status="failed")
        assert not server.store.load(cache_project["id"]).shots[0].prompt
        assert len(prompt_calls) == 4
        reused = result(client, client.post(cache_route + "/batch-images"))
        assert len(prompt_calls) == 4 and cache_project["id"] in picture_calls[-1]
        assert reused["result"]["project"]["shots"][0]["prompt"].startswith("画面：")

    from app.providers import Uncertain

    uncertain_project = create(client, {"working_text": captions[0], "shots": [{"text": captions[0]}]})
    uncertain_route = f"/api/projects/{uncertain_project['id']}/shots"
    uncertain_calls = []

    async def uncertain_transport(_api, method, endpoint, **kwargs):
        uncertain_calls.append(endpoint)
        raise Uncertain("模拟提交后连接中断")

    with patch.object(Secrets, "get", classmethod(lambda cls, *args: "offline-fixture")), \
         patch.object(server.API, "request", uncertain_transport):
        unknown = result(client, client.post(uncertain_route + "/batch-images"), status="review_required")
        assert client.post(f"/api/tasks/{unknown['id']}/retry", json={}).status_code == 409
        stopped = result(client, client.post(uncertain_route + "/prompts"), status="review_required")
        assert "提交结果不确定" in stopped["error"]
    assert uncertain_calls == ["chat/completions"]
    print("PASS: prompt batches checkpoint, both entry points resume, and an already recorded LLM response avoids a repeat request")

    # Batch confirm for stale materials, storyboard confirm, and single-shot voice_script sync.
    batch_proj = client.post("/api/projects/import-copy", json={"project_path": str(sample_manifest)}).raise_for_status().json()["project"]
    p_obj = server.store.load(batch_proj["id"])
    server.bridge.remember_material_inputs(p_obj)
    server.store.save(p_obj)
    batch_proj = client.get(f"/api/projects/{batch_proj['id']}").raise_for_status().json()["project"]
    batch_route = f"/api/projects/{batch_proj['id']}"
    batch_proj = client.put(batch_route, json={
        "updated": batch_proj["updated"],
        "voice_script": "第一镜配音\n\n第二镜配音" if len(batch_proj["shots"]) == 2 else "第一镜配音",
    }).raise_for_status().json()["project"]
    # Change ratio, voice & draft_text to trigger image/audio stale + storyboard_stale.
    first_shot_id = batch_proj["shots"][0]["id"]
    changed_style = client.put(batch_route, json={
        "updated": batch_proj["updated"],
        "ratio": "16:9" if batch_proj["ratio"] != "16:9" else "9:16",
        "voice_id": "female-shaonv" if batch_proj["voice_id"] != "female-shaonv" else "male-qn-qingse",
        "working_text": batch_proj["working_text"] + " 追加一句。",
    }).raise_for_status().json()["project"]
    assert changed_style["stale_materials"] and changed_style["storyboard_stale"] is True
    assert changed_style["voice_script"] == ""
    accepted_all = client.post(batch_route + "/shots/accept-materials", json={
        "kind": "all",
        "updated": changed_style["updated"],
    }).raise_for_status().json()
    assert accepted_all["accepted_count"] >= 1 and not accepted_all["project"]["stale_materials"]
    confirmed_sb = client.post(batch_route + "/storyboard/confirm", json={
        "updated": accepted_all["project"]["updated"],
    }).raise_for_status().json()["project"]
    assert confirmed_sb["storyboard_stale"] is False
    # Shot narration edit updates aligned voice_script.
    if len(confirmed_sb["shots"]) == 1:
        vs_set = client.put(batch_route, json={
            "updated": confirmed_sb["updated"],
            "voice_script": "旧单镜配音",
        }).raise_for_status().json()["project"]
        shot_edited = client.put(f"{batch_route}/shots/{first_shot_id}", json={
            "narration": "买2张车票回家",
        }).raise_for_status().json()["project"]
        assert shot_edited["voice_script"] == "买两张车票回家"
    print("PASS: batch accept-materials, storyboard/confirm, and single-shot voice_script sync")

print(f"Workflow regressions passed. Data: {root}")
