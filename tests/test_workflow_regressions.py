"""Offline business regressions using generated media or an explicit local sample."""

import json
import asyncio
import base64
import datetime
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import threading
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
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


def block(*args, **kwargs):
    raise OSError("回归测试禁止外部网络及凭证写入")


async def block_async(*args, **kwargs):
    block()


httpx.HTTPTransport.handle_request = block
httpx.AsyncHTTPTransport.handle_async_request = block_async
Secrets.get = classmethod(lambda cls, *args: "")
Secrets.set = classmethod(block)

def make_sample_media():
    from PIL import Image, ImageDraw

    source = root / "sample-project"
    source.mkdir()
    wav_path = source / "sample.wav"
    image_path = source / "sample.png"
    duration_seconds = 18
    sample_rate = 16000
    with wave.open(str(wav_path), "wb") as wav:
        wav.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(sample_rate * duration_seconds * 2))
    image = Image.new("RGB", (540, 960), (32, 64, 96))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 480, 539, 959), fill=(192, 144, 64))
    draw.ellipse((95, 160, 445, 800), fill=(80, 144, 112))
    image.save(image_path)

    narration = "山间的晨雾慢慢散去。"
    manifest = source / "project.json"
    manifest.write_text(json.dumps({
        "id": "offline-sample-project",
        "title": "离线图文样本",
        "working_text": narration,
        "storyboard_text_hash": server.digest(narration),
        "width": 540,
        "height": 960,
        "bgm_mode": "none",
        "shots": [{
            "id": "offline-sample-shot",
            "text": narration,
            "image": image_path.name,
            "audio": wav_path.name,
            "duration_us": duration_seconds * 1_000_000,
            "subtitles": [{"text": narration, "start_us": 0, "end_us": 3_000_000}],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    return manifest, wav_path


if len(sys.argv) == 1:
    sample_manifest, sample_wav = make_sample_media()
elif len(sys.argv) == 3:
    sample_manifest, sample_wav = (Path(arg).resolve() for arg in sys.argv[1:])
else:
    raise SystemExit("Usage: test_workflow_regressions.py [project.json sample.wav]")


def result(client, response, status="succeeded"):
    response.raise_for_status()
    submission = response.json()
    tid = submission["task_id"]
    assert set(submission) == {"task_id", "status", "task"}
    assert submission["task"]["id"] == tid
    assert submission["task"]["status"] == submission["status"]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        job = client.get(f"/api/tasks/{tid}").raise_for_status().json()
        assert job["task"] == {key: value for key, value in job.items() if key != "task"}
        assert job["id"] == tid
        if job["status"] not in ("queued", "running", "cancelling"):
            assert job["status"] == status, job["error"]
            return job
        time.sleep(.025)
    raise AssertionError("任务未到终态")


def create(client, data):
    return client.post("/api/projects", json=data).raise_for_status().json()["project"]


with TestClient(server.app, base_url="http://127.0.0.1") as client:
    # Readiness and caller boundary.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/session").status_code == 403
    assert client.post("/api/session", headers={"X-Studio-Client": "workbench", "Origin": "https://audit.example"}).status_code == 403
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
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

    damaged = create(client, {"title": "有历史扩展字段的项目", "shots": [{"text": "可读镜头"}]})
    damaged_id = damaged["id"]
    damaged_route = f"/api/projects/{damaged_id}"
    stored_project = server.store.load(damaged_id)
    raw = stored_project.snapshot()
    raw["previous_version_metadata"] = {"keep_in_backup": True}
    raw["shots"][0]["previous_mirror_field"] = "历史字段"
    raw["shots"].append(None)
    serialized = json.dumps(raw, ensure_ascii=False)
    with server.store.connect() as connection:
        connection.execute("UPDATE projects SET data=? WHERE id=?", (serialized, damaged_id))

    detail = client.get(damaged_route).raise_for_status().json()["project"]
    listed = next(item for item in client.get("/api/projects").raise_for_status().json()["projects"] if item["id"] == damaged_id)
    warning = "shots[1] 不是有效镜头"
    assert detail["structure_repair_required"] and detail["data_warning"] == warning
    assert listed["shot_count"] == len(detail["shots"]) == 1 and listed["export_blockers"] == [warning]
    aborted = result(client, client.post(damaged_route + "/export", json={"draft_root": str(root / "damaged-export")}), "failed")
    assert aborted["error"] == warning and not (root / "damaged-export").exists()
    assert client.put(damaged_route, json={"title": "无意进行修复"}).status_code == 400
    with server.store.connect() as connection:
        assert connection.execute("SELECT data FROM projects WHERE id=?", (damaged_id,)).fetchone()["data"] == serialized

    repaired = client.put(damaged_route, json={
        "updated": detail["updated"], "shots": detail["shots"], "confirm_structure_repair": True,
    }).raise_for_status().json()["project"]
    assert not repaired.get("structure_repair_required") and repaired["shots"][0]["text"] == "可读镜头"
    [backup] = server.store.project_dir(stored_project).glob("project.recovery-*.json")
    assert json.loads(backup.read_text(encoding="utf-8")) == raw
    print("PASS: damaged project list and detail agree, export blocks, and explicit repair preserves the original snapshot")

    identities = create(client, {"shots": [{"text": "保留镜头"}]})
    identities_id = identities["id"]
    identities_route = f"/api/projects/{identities_id}"
    saved_identity = identities["shots"][0]["id"]
    identity_project = server.store.load(identities_id)
    raw = identity_project.snapshot()
    raw["shots"].extend([{"text": "缺少标识"}, {"id": saved_identity, "text": "重复标识"}, {"id": [], "text": "非法标识"}])
    serialized = json.dumps(raw, ensure_ascii=False)
    with server.store.connect() as connection:
        connection.execute("UPDATE projects SET data=? WHERE id=?", (serialized, identities_id))
    identity_view = client.get(identities_route).raise_for_status().json()["project"]
    shots = identity_view["shots"]
    assert identity_view["structure_repair_required"]
    assert [shot["text"] for shot in shots] == ["保留镜头", "缺少标识", "重复标识", "非法标识"]
    projected_ids = [shot["id"] for shot in shots]
    assert projected_ids[0] == saved_identity and len(set(projected_ids)) == 4
    assert [shot["id"] for shot in client.get(identities_route).raise_for_status().json()["project"]["shots"]] == projected_ids
    assert client.put(identities_route, json={"shots": shots}).status_code == 400
    assert result(client, client.post(identities_route + "/shots/prompts", json={}), "failed")["error"] == identity_view["data_warning"]
    with server.store.connect() as connection:
        assert connection.execute("SELECT data FROM projects WHERE id=?", (identities_id,)).fetchone()["data"] == serialized
    updated = client.put(identities_route, json={
        "updated": identity_view["updated"], "shots": shots, "confirm_structure_repair": True,
    }).raise_for_status().json()["project"]
    assert [shot["id"] for shot in updated["shots"]] == projected_ids and not updated.get("structure_repair_required")
    [backup] = server.store.project_dir(identity_project).glob("project.recovery-*.json")
    assert json.loads(backup.read_text(encoding="utf-8")) == raw
    print("PASS: damaged shot IDs project consistently, preserve readable content and require explicit repair")

    unreadable = create(client, {"title": "无法解析的项目"})
    unreadable_id = unreadable["id"]
    unreadable_route = f"/api/projects/{unreadable_id}"
    with server.store.connect() as connection:
        connection.execute("UPDATE projects SET data=? WHERE id=?", ('{"shots": [', unreadable_id))
    opened = client.get(unreadable_route)
    assert opened.status_code == 400 and "JSON" in opened.json()["detail"]
    assert client.get(f"/api/projects/{server.uid()}").status_code == 404
    refused = client.post(unreadable_route + "/export")
    assert refused.status_code == 400 and refused.json() == opened.json()
    projects = client.get("/api/projects").raise_for_status().json()["projects"]
    listed = next(project for project in projects if project["id"] == unreadable_id)
    assert listed["title"] == unreadable["title"] and listed["export_blockers"] == [opened.json()["detail"]]
    invalid_manifest = root / "unreadable-manifest" / "project.json"
    invalid_manifest.parent.mkdir()
    invalid_manifest.write_text('{"shots": [', encoding="utf-8-sig")
    refused = client.post("/api/projects/import-copy", json={"project_path": str(invalid_manifest)})
    assert refused.status_code == 400 and refused.json() == opened.json()
    with server.store.connect() as connection:
        connection.execute("UPDATE projects SET data=? WHERE id=?", ("[]", unreadable_id))
    wrong_shape = client.get(unreadable_route)
    assert wrong_shape.status_code == 400 and "不是对象" in wrong_shape.json()["detail"]
    print("PASS: unreadable project snapshots report data errors instead of missing projects")

    current_speed = client.get(uri).raise_for_status().json()["project"]
    baseline_speed = current_speed["speed"]
    for payload, expected in (
        ({"speed": baseline_speed, "speech_speed": 1.35, "speech_rate": baseline_speed}, 1.35),
        ({"speed": 1.5, "speech_speed": 1.35, "speech_rate": 1.4}, 1.5),
        ({"speech_speed": 1.1, "speech_rate": 1.5}, 1.1),
        ({"speech_speed": 1.2, "speech_rate": 1.25}, 1.25),
    ):
        current_speed = client.put(uri, json=payload).raise_for_status().json()["project"]
        assert current_speed["speed"] == expected, current_speed["speed"]
        assert current_speed["speech_speed"] == current_speed["speech_rate"] == expected
    assert client.get(uri).raise_for_status().json()["project"]["speech_speed"] == 1.25
    print("PASS: TTS speed aliases preserve edits and return the same value")

    project_aliases = {
        "name": ("title", "别名项目"), "video_url": ("source_url", "https://fixture.example/video"),
        "source_text": ("original_text", "原文"), "draft_text": ("working_text", "稿件"),
        "aspect_ratio": ("ratio", "3:4"), "show_person_name": ("person_name_enabled", True),
        "show_disclaimer": ("disclaimer_enabled", True), "intake": ("intake_info", {"fixture": True}),
    }
    shot_aliases = {
        "narration": ("text", "一段旁白"), "image_prompt": ("prompt", "画面"),
        "image_path": ("image", ""), "audio_path": ("audio", ""), "history_images": ("image_history", []),
    }
    aliased_project = create(client, {
        **{alias: value for alias, (_, value) in project_aliases.items()},
        "track": "general", "voice": "fixture-voice",
        "shots": [{**{alias: value for alias, (_, value) in shot_aliases.items()}, "duration": 1.25}],
    })
    reread_aliases = client.get(f"/api/projects/{aliased_project['id']}").raise_for_status().json()["project"]
    for alias, (canonical, value) in project_aliases.items():
        assert reread_aliases[alias] == reread_aliases[canonical] == value
    for alias, (canonical, value) in shot_aliases.items():
        assert reread_aliases["shots"][0][alias] == reread_aliases["shots"][0][canonical] == value
    assert reread_aliases["voice_id"] == "fixture-voice" and "voice" not in reread_aliases
    assert reread_aliases["category"] == "general" and "track" not in reread_aliases
    assert reread_aliases["updated_at"] == reread_aliases["updated"]
    assert reread_aliases["shots"][0]["duration_us"] == 1_250_000
    print("PASS: project and shot aliases round trip without broadening the legacy response")

    # Legacy task files and provider usage payloads share the records endpoint.
    stamp = server.now()
    task_id, old_task_id = server.uid(), server.uid()
    hit = {"created": stamp, "kind": "titles", "provider": "offline", "model": "cached-model"}
    journal_dir = server.store.root / "studio-tasks"
    server.atomic_json(journal_dir / f"{task_id}.json", {
        "id": task_id, "created": stamp, "status": "succeeded", "project_id": p["id"],
        "cache_hits": [None, {"kind": "tts"}, {"kind": "image", "created": 123}, hit],
    })
    server.atomic_json(journal_dir / f"{old_task_id}.json", {
        "id": old_task_id, "created": stamp, "status": "succeeded", "cache_hits": None,
    })
    paid_id = server.store.attempt("titles", p["id"], {"model": "paid-model", "user": "test"}, "offline")
    unknown_cost_id = server.store.attempt("titles", p["id"], {"model": "other-model"}, "offline")
    with server.store.connect() as conn:
        for aid, cost in ((paid_id, 0.25), (unknown_cost_id, 10 ** 500)):
            conn.execute("UPDATE attempts SET data = json_set(data, '$.usage', json(?)), status = ? WHERE id = ?",
                         (json.dumps({"cost_usd": cost}), "succeeded", aid))
    records = {row["id"]: row for row in client.get("/api/records").raise_for_status().json()["records"]}
    assert records[f"{task_id}-cache-3"] == {
        **hit, "id": f"{task_id}-cache-3", "status": "succeeded", "cache_hit": True,
        "cost": 0, "currency": "", "scope": p["id"],
    }
    assert not any(f"{task_id}-cache-{index}" in records for index in range(3))
    assert not any(key.startswith(f"{old_task_id}-cache-") for key in records)
    assert records[paid_id]["model"] == "paid-model" and records[paid_id]["cache_hit"] is False
    assert (records[paid_id]["cost"], records[paid_id]["currency"]) == (0.25, "USD")
    assert (records[unknown_cost_id]["cost"], records[unknown_cost_id]["currency"]) == (None, "")
    print("PASS: valid invocation records remain visible alongside malformed legacy cache entries and invalid costs")

    legacy_result_id = server.uid()
    legacy_result = {"id": legacy_result_id, "created": stamp, "status": "succeeded",
                     "result": {"cost": float("inf"), "metrics": [float("nan"), float("-inf"), 4.5]}}
    legacy_result_path = journal_dir / f"{legacy_result_id}.json"
    server.atomic_json(legacy_result_path, legacy_result)
    original_journal = legacy_result_path.read_bytes()
    expected_result = {"cost": None, "metrics": [None, None, 4.5]}
    read_task = client.get(f"/api/tasks/{legacy_result_id}").raise_for_status().json()["task"]
    assert read_task["result"] == expected_result and read_task["status"] == "succeeded"
    listed = client.get("/api/tasks").raise_for_status().json()["tasks"]
    assert next(task for task in listed if task["id"] == legacy_result_id) == read_task
    assert legacy_result_path.read_bytes() == original_journal
    print("PASS: legacy task results with nonfinite numbers are readable without rewriting their journal")

    class RecordsClock(datetime.datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2040, 1, 4, 0, 0, 0, 250_000, tzinfo=tz)

    boundary = datetime.datetime(2040, 1, 1, 0, 0, 0, 250_000, tzinfo=datetime.timezone.utc)
    stamps = [(boundary + datetime.timedelta(microseconds=offset)).isoformat() for offset in (-1, 0, 1)]
    boundary_attempts = [server.store.attempt("titles", p["id"], {}, "offline") for _ in stamps]
    with server.store.connect() as conn:
        conn.executemany("UPDATE attempts SET created=?, updated=? WHERE id=?",
                         [(created, created, aid) for created, aid in zip(stamps, boundary_attempts)])
    boundary_task_id = server.uid()
    server.atomic_json(journal_dir / f"{boundary_task_id}.json", {
        "id": boundary_task_id, "created": stamps[-1], "status": "succeeded", "project_id": p["id"],
        "cache_hits": [{**hit, "created": created} for created in stamps],
    })
    with patch.object(datetime, "datetime", RecordsClock):
        bounded = client.get("/api/records?days=3").raise_for_status().json()["records"]
    assert {row["id"] for row in bounded} == {
        *boundary_attempts[1:], f"{boundary_task_id}-cache-1", f"{boundary_task_id}-cache-2",
    }
    assert [row["created"] for row in bounded] == [stamps[-1], stamps[-1], stamps[1], stamps[1]]
    print("PASS: attempts and cache hits share the exact UTC history boundary")

    crowded = root / "crowded-task-history"
    crowded_tasks = server.bridge.TaskManager(crowded)
    for index in range(102):
        entry_id = server.uid()
        created = (boundary + datetime.timedelta(seconds=index)).isoformat()
        entry = {"id": entry_id, "created": created, "status": "succeeded"}
        if index == 0:
            oldest_task_id = entry_id
            entry["created"] = stamps[0]
            entry["cache_hits"] = [{**hit, "created": stamps[1]}]
        path = crowded / f"{entry_id}.json"
        server.atomic_json(path, entry)
        os.utime(path, (2000 + index, 2000 + index))
    assert oldest_task_id not in {entry["id"] for entry in crowded_tasks.list_all(limit=100)}
    with patch.object(server, "tasks", crowded_tasks), patch.object(datetime, "datetime", RecordsClock):
        invocation_rows = client.get("/api/records?days=3").raise_for_status().json()["records"]
    assert f"{oldest_task_id}-cache-0" in {row["id"] for row in invocation_rows}
    print("PASS: cache events use their own timestamp even when their task is outside the latest 100")

    # Config and legacy comment routes see the same persisted rows.
    template = client.post("/api/comment-guide/templates", json={"name": "测试模板", "content": "本地模板"}).raise_for_status().json()["template"]
    template_uri = f"/api/comment-guide/templates/{template['id']}"
    assert client.put(template_uri, json={"name": "已更新"}).raise_for_status().json()["template"]["name"] == "已更新"
    assert client.delete(template_uri).status_code == 200
    stable_template = {"id": "old-usable", "name": "可用模板", "content": "请阅读{book_name}", "legacy_note": "保留"}
    damaged_templates = [None, {"name": "缺正文的历史模板"}, stable_template, {"id": [], "content": "错误标识"}]
    server.store.set_setting("comment_guide_templates", damaged_templates)
    listed_templates = client.get("/api/comment-guide/templates").raise_for_status().json()["templates"]
    assert listed_templates == [stable_template]
    assert client.get("/api/settings").raise_for_status().json()["comment_templates"] == listed_templates
    rendered = client.post("/api/comment-guide/render", json={"book_name": "样书"}).raise_for_status().json()["text"]
    assert "样书" in rendered
    updated_template = {**stable_template, "name": "手工修改的模板"}
    reply = client.put("/api/comment-guide/templates/old-usable", json={"name": updated_template["name"]})
    assert reply.raise_for_status().json()["templates"] == [updated_template]
    assert server.store.setting("comment_guide_templates") == [
        damaged_templates[0], damaged_templates[1], updated_template, damaged_templates[3],
    ]
    created_template = client.post("/api/comment-guide/templates", json={
        "id": "  ", "name": "新增模板", "content": "正文",
    }).raise_for_status().json()["template"]
    assert created_template["id"].strip()
    removed = client.delete("/api/comment-guide/templates/old-usable").raise_for_status().json()
    assert removed["templates"] == [created_template]
    assert server.store.setting("comment_guide_templates") == [
        damaged_templates[0], damaged_templates[1], damaged_templates[3], created_template,
    ]
    client.put("/api/settings/comment-templates", json={"templates": []}).raise_for_status()
    print("PASS: template listing, rendering and single-item edits agree around malformed history")
    assert client.put("/api/settings/jianying-presets", json={"presets": []}).json()["presets"] == []
    preset_route = "/api/settings/jianying-presets"
    save_setting = server.store.set_setting
    first_preset = {"id": "first-preset", "name": "提交的剪映模板", "dynamics_template": {"animation": ["缩放"]}}
    later_preset = {"id": "later-preset", "name": "另一请求的模板"}

    def save_with_later_request(key, value):
        save_setting(key, value)
        if key == "jianying_presets" and value[0]["id"] == first_preset["id"]:
            save_setting(key, [later_preset])

    with patch.object(server.store, "set_setting", side_effect=save_with_later_request):
        submitted = client.put(preset_route, json={"presets": [first_preset]}).raise_for_status().json()["presets"]
    assert submitted[0]["id"] == first_preset["id"]
    assert submitted[0]["dynamics_template"] == server._sanitize_dynamics_template(first_preset["dynamics_template"])
    assert client.get(preset_route).raise_for_status().json()["presets"] == [later_preset]

    invalid_preset = {"id": "invalid-dynamics", "name": "旧模板", "dynamics_template": "not an object"}
    assert client.put(preset_route, json={"presets": [invalid_preset]}).status_code == 400
    assert client.get(preset_route).raise_for_status().json()["presets"] == [later_preset]
    save_setting("jianying_presets", [invalid_preset])
    assert client.get(preset_route).raise_for_status().json()["presets"][0]["dynamics_template"]["animation"] == ["缩放"]
    assert server.store.setting("jianying_presets") == [invalid_preset]
    client.put(preset_route, json={"presets": []}).raise_for_status()
    fresh = client.get("/api/settings").json()
    assert not fresh["intake_config"]["has_hhm_key"]
    recommended = fresh["voice_options"][0]
    original_voices = server.store.setting("cloned_voices", [])
    try:
        server.store.set_setting("cloned_voices", 7)
        assert client.get("/api/settings").raise_for_status().json()["voice_options"] == fresh["voice_options"]
        old_voices = [
            None, {"voice_id": ["bad"]}, {"voice_id": "  "},
            {"voice_id": recommended["value"], "name": "不覆盖推荐音色"},
            {"voice_id": 345, "name": "历史数字音色"},
            {"voice_id": "345", "name": "重复字符串音色"},
            {"voice_id": " fixture-clone ", "name": "本地克隆"},
        ]
        server.store.set_setting("cloned_voices", old_voices)
        options = client.get("/api/settings").raise_for_status().json()["voice_options"]
        by_id = {item["value"]: item for item in options}
        assert len(options) == len(by_id) == len(fresh["voice_options"]) + 2
        assert options[0] == recommended
        assert by_id["345"]["label"] == "历史数字音色（克隆音色）"
        assert by_id["fixture-clone"]["label"] == "本地克隆（克隆音色）"
        assert server.store.setting("cloned_voices") == old_voices
    finally:
        server.store.set_setting("cloned_voices", original_voices)
    print("PASS: voice catalog keeps recommended and valid legacy choices despite malformed or duplicate entries")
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
    print("PASS: preferences, templates, project and default model resolution")

    legacy_selection = profiles[0]["id"] + "::first-1"
    aliased_selection = client.put(uri, json={"llm_profile_id": spec, "llm_model": legacy_selection}).raise_for_status().json()
    assert aliased_selection["project"]["llm_profile_id"] == legacy_selection
    assert server._get_project_llm_profile(server.store.load(p["id"]))["model"] == "first-1"
    canon_selection = client.put(uri, json={"llm_profile_id": spec, "llm_model": legacy_selection}).raise_for_status().json()
    assert canon_selection["project"]["llm_profile_id"] == spec
    assert server._get_project_llm_profile(server.store.load(p["id"]))["model"] == "second-2"
    cleared = client.put(uri, json={"llm_profile_id": "", "llm_model": spec}).raise_for_status().json()
    assert cleared["project"]["llm_profile_id"] == ""
    client.put(uri, json={"llm_profile_id": spec}).raise_for_status()
    print("PASS: project LLM aliases preserve legacy edits, canonical changes and reset")

    calibration_calls = []

    async def capture_calibration(_store, config, cues, reference, **_kwargs):
        calibration_calls.append((config["id"], config["model"], reference))
        return cues, 0

    split_model = {"llm_profile_id": profiles[1]["id"], "llm_model": "second-2"}
    combined_model = {"llm_model": spec}
    legacy_default_model = {"llm_model": "first-1"}
    for endpoint in ("/api/whisper/calibrate", "/api/tools/subtitle/calibrate"):
        with patch.object(server, "calibrate_cues_llm", capture_calibration):
            for selection in (split_model, combined_model, legacy_default_model):
                calibration = client.post(endpoint, json={"mode": "llm", "ref_text": "校准参考", **selection})
                result(client, calibration)
    assert calibration_calls == [
        (profiles[1]["id"], "second-2", "校准参考"),
        (profiles[1]["id"], "second-2", "校准参考"),
        (profiles[0]["id"], "first-1", "校准参考"),
    ] * 2, calibration_calls
    print("PASS: subtitle calibration routes interpret combined and legacy model parameters consistently")

    catalog_profile = {
        "id": profiles[0]["id"], "kind": "llm", "kinds": ["llm"], "provider": "openai",
        "name": "Offline catalog snapshot", "model": "catalog-model",
        "enabled_models": ["catalog-model", "excluded-model"],
        "model_capabilities": {"catalog-model": ["llm"], "excluded-model": []},
        "secret_ref": "fixture-catalog-secret",
    }
    changed_catalog = {**catalog_profile, "name": "Changed catalog", "model": "new-catalog-model",
                       "enabled_models": ["new-catalog-model"], "model_capabilities": {}}
    credential_reads = []

    def read_catalog_credential(_cls, ref):
        if ref != catalog_profile["secret_ref"]:
            return ""
        credential_reads.append(ref)
        return "offline-fixture" if len(credential_reads) == 1 else ""

    with patch.object(server.bridge, "_read_profile_registry", side_effect=[
        ([catalog_profile], []), ([changed_catalog], []),
    ]) as registry, patch.object(Secrets, "get", classmethod(read_catalog_credential)):
        catalog_settings = client.get("/api/settings").raise_for_status().json()
    assert registry.call_count == 1 and credential_reads == [catalog_profile["secret_ref"]]
    [client_profile] = catalog_settings["profiles"]
    assert client_profile["has_key"] and client_profile["declared_models"]["excluded-model"] == []
    assert catalog_settings["providers"] == catalog_settings["profiles"]
    assert catalog_settings["llm_choices"] == [{
        "profile_id": client_profile["id"], "profile_name": client_profile["name"],
        "model": "catalog-model", "label": "Offline catalog snapshot · catalog-model", "has_key": True,
    }]
    print("PASS: settings provider list and LLM choices share the same catalog and credential state")

    class FailSecondSetting(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.startswith("INSERT OR REPLACE INTO settings") and parameters[0] == "llm_model":
                raise sqlite3.OperationalError("fixture model settings write failure")
            return super().execute(sql, parameters)

    def faulty_settings_connection():
        connection = sqlite3.connect(server.store.db, timeout=15, factory=FailSecondSetting)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    updates = {"llm_provider_id": profiles[1]["id"], "llm_model": "second-2"}
    with patch.object(server.store, "connect", side_effect=faulty_settings_connection):
        try:
            client.put("/api/settings", json=updates)
        except sqlite3.OperationalError as error:
            assert str(error) == "fixture model settings write failure"
        else:
            raise AssertionError("expected the second setting write to fail")
    config = client.get("/api/settings").raise_for_status().json()
    assert (config["llm_provider_id"], config["llm_model"]) == (profiles[0]["id"], "first-2")
    assert server.get_profile("llm")["model"] == "first-2"
    print("PASS: model preferences roll back together when the second setting write fails")

    first_root, second_root, third_root = (str(root / label) for label in ("drafts-one", "drafts-two", "drafts-three"))
    client.put("/api/settings", json={"draft_root": first_root}).raise_for_status()
    first_write = threading.Event()
    release_write = threading.Event()
    second_request_ready = threading.Event()

    class PreferenceAliasRace(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql == "BEGIN IMMEDIATE" and first_write.is_set():
                second_request_ready.set()
            result = super().execute(sql, parameters)
            if (sql.startswith("INSERT OR REPLACE INTO settings") and parameters[0] == "draft_root"
                    and json.loads(parameters[1]) == second_root and not first_write.is_set()):
                first_write.set()
                assert release_write.wait(5)
            return result

    def racing_preferences_connection():
        conn = sqlite3.connect(server.store.db, timeout=15, factory=PreferenceAliasRace)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    resolve_alias = server._resolve_alias_value

    def observe_alias(payload, alias, canonical, current):
        if payload.get(alias) == third_root:
            second_request_ready.set()
        return resolve_alias(payload, alias, canonical, current)

    with patch.object(server.store, "connect", side_effect=racing_preferences_connection), patch.object(
        server, "_resolve_alias_value", observe_alias
    ), ThreadPoolExecutor(max_workers=2) as pool:
        first_request = pool.submit(client.put, "/api/settings", json={"draft_root": second_root})
        try:
            assert first_write.wait(5)
            second_request = pool.submit(client.put, "/api/settings", json={
                "draft_root": second_root, "jianying_draft_root": third_root,
            })
            assert second_request_ready.wait(5)
        finally:
            release_write.set()
        first_request.result(timeout=10).raise_for_status()
        updated = second_request.result(timeout=10).raise_for_status().json()
    assert updated["draft_root"] == updated["jianying_draft_root"] == third_root
    assert server.store.setting("draft_root") == third_root
    print("PASS: concurrent setting aliases resolve from the current value inside the write transaction")

    disposable = client.post("/api/providers", json={
        "id": "fixture-deletable-provider", "name": "Fixture", "kinds": ["llm"], "model": "fixture",
    }).raise_for_status().json()["profile"]
    delete_route = f"/api/providers/{disposable['id']}"

    class FailProviderListWrite(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            if sql.startswith("INSERT OR REPLACE INTO settings") and parameters[0] == "profiles":
                raise sqlite3.OperationalError("fixture provider list write failure")
            return super().execute(sql, parameters)

    def faulty_profile_connection():
        connection = sqlite3.connect(server.store.db, timeout=15, factory=FailProviderListWrite)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    before_delete = server.store.read_settings("profiles", "deleted_profile_ids")
    with patch.object(server.store, "connect", side_effect=faulty_profile_connection):
        try:
            client.delete(delete_route)
        except sqlite3.OperationalError as error:
            assert str(error) == "fixture provider list write failure"
        else:
            raise AssertionError("expected the provider list write to fail")
    assert server.store.read_settings("profiles", "deleted_profile_ids") == before_delete
    assert server.get_profile_by_id(disposable["id"])["model"] == "fixture"
    assert client.delete(delete_route).raise_for_status().json() == {"ok": True}
    assert client.delete(delete_route).status_code == 404
    print("PASS: provider removal and suppression marker commit and roll back together")

    model_provider = client.post("/api/providers", json={
        "id": "fixture-fetch-provider", "name": "Fixture", "kinds": ["llm"], "model": "fixture",
        "base_url": "http://127.0.0.1:9001/v1", "available_models": ["fixture"],
    }).raise_for_status().json()["profile"]
    model_route = f"/api/providers/{model_provider['id']}"
    requested = threading.Event()
    finish_fetch = threading.Event()

    def bind_fetch_source(api, _store, config, _token):
        api.config = config

    async def fetch_fixture(api):
        requested.set()
        assert await asyncio.to_thread(finish_fetch.wait, 5)
        return [f"models-from-{api.config['base_url']}"]

    with patch.object(server.API, "__init__", bind_fetch_source), patch.object(
        server.API, "list_models", fetch_fixture
    ), ThreadPoolExecutor(max_workers=1) as pool:
        pending_fetch = pool.submit(client.post, model_route + "/fetch-models", json={})
        try:
            assert requested.wait(5)
            updated = client.put(model_route, json={"base_url": "http://127.0.0.1:9002/v1"})
            updated.raise_for_status()
        finally:
            finish_fetch.set()
        assert pending_fetch.result(timeout=5).status_code == 409
        current = server.get_profile_by_id(model_provider["id"])
        assert current["base_url"] == "http://127.0.0.1:9002/v1" and current["available_models"] == ["fixture"]
        accepted = client.post(model_route + "/fetch-models", json={}).raise_for_status().json()
        assert accepted["models"] == ["models-from-http://127.0.0.1:9002/v1"]
        assert server.get_profile_by_id(model_provider["id"])["available_models"] == accepted["models"]

        requested.clear()
        finish_fetch.clear()
        pending_fetch = pool.submit(client.post, model_route + "/fetch-models", json={})
        try:
            assert requested.wait(5)
            client.delete(model_route).raise_for_status()
        finally:
            finish_fetch.set()
        assert pending_fetch.result(timeout=5).status_code == 409
        assert all(p["id"] != model_provider["id"] for p in client.get("/api/providers").json()["providers"])
    print("PASS: model discovery applies only to the provider configuration that initiated the request")

    # Both request threads reach SQLite's write path before either can finish.
    gate = threading.Barrier(2, timeout=5)
    connection_factory = server.store.connect

    def concurrent_write_connection(settings_key="comment_guide_templates"):
        connection = connection_factory()
        started_write = False

        def trace(sql):
            nonlocal started_write
            if not started_write and (sql == "BEGIN IMMEDIATE" or
                                      (sql.startswith("INSERT OR REPLACE INTO settings") and settings_key in sql)):
                started_write = True
                gate.wait()

        connection.set_trace_callback(trace)
        return connection

    template_path = "/api/comment-guide/templates"
    new_template = {"id": "concurrent-template", "name": "并发模板", "content": "本地测试"}
    with patch.object(server.store, "connect", side_effect=concurrent_write_connection), ThreadPoolExecutor(max_workers=2) as pool:
        replies = [pool.submit(client.post, template_path, json=new_template) for _ in range(2)]
        assert sorted(reply.result(timeout=10).status_code for reply in replies) == [200, 409]
        distinct_ids = ("concurrent-distinct-first", "concurrent-distinct-second")
        replies = [pool.submit(client.post, template_path, json={**new_template, "id": tid}) for tid in distinct_ids]
        assert [reply.result(timeout=10).status_code for reply in replies] == [200, 200]
    assert not gate.broken
    saved_ids = [item["id"] for item in client.get(template_path).json()["templates"]]
    assert saved_ids.count(new_template["id"]) == 1 and set(distinct_ids).issubset(saved_ids)
    print("PASS: concurrent template writes reject duplicate IDs and preserve distinct templates")

    provider_endpoints = ["/api/providers", "/api/settings/profiles"]
    left_id, right_id = "concurrent-provider-left", "concurrent-provider-right"
    new_provider = {"name": "Concurrent provider", "kinds": ["llm"], "model": "fixture"}
    with patch.object(server.store, "connect", side_effect=lambda: concurrent_write_connection("profiles")), ThreadPoolExecutor(max_workers=2) as pool:
        replies = [pool.submit(client.post, endpoint, json={**new_provider, "id": pid})
                   for endpoint, pid in zip(provider_endpoints, (left_id, right_id))]
        for reply in replies:
            reply.result(timeout=10).raise_for_status()
        provider_ids = {profile["id"] for profile in client.get("/api/providers").json()["providers"]}
        assert {left_id, right_id}.issubset(provider_ids)

        duplicate_id = "concurrent-provider-duplicate"
        replies = [pool.submit(client.post, endpoint, json={**new_provider, "id": duplicate_id})
                   for endpoint in provider_endpoints]
        assert sorted(reply.result(timeout=10).status_code for reply in replies) == [200, 400]

        replies = [pool.submit(client.put, f"{endpoint}/{left_id}", json=patch_data)
                   for endpoint, patch_data in zip(provider_endpoints, ({"name": "Renamed"}, {"reasoning_effort": "low"}))]
        for reply in replies:
            reply.result(timeout=10).raise_for_status()
    assert not gate.broken
    final_provider = server.get_profile_by_id(left_id)
    assert final_provider["name"] == "Renamed" and final_provider["reasoning_effort"] == "low"

    print("PASS: legacy and current provider mutations preserve concurrent edits")

    # Unconfigured settings should describe the same selectable defaults as runtime.
    fixture_profiles = [
        {"id": "no-renderer", "name": "No renderer", "kind": "image", "kinds": ["image"],
         "provider": "openai", "model": "unclassified", "model_capabilities": {"unclassified": []}},
        {"id": "mixed-renderer", "name": "Mixed renderer", "kind": "image", "kinds": ["image", "tts"],
         "provider": "openai", "model": "voice", "enabled_models": ["voice", "scene"],
         "model_capabilities": {"voice": ["tts"], "scene": ["image"]}},
    ]
    read_settings = server.store.read_settings

    def fixture_settings(*keys, **options):
        values = read_settings(*keys, **options)
        if "profiles" in keys:
            values["profiles"] = fixture_profiles
        return values

    with patch.object(server.store, "read_settings", side_effect=fixture_settings):
        config = client.get("/api/settings").raise_for_status().json()
        for prefix, kind, model in (("image", "image", "scene"), ("audio", "tts", "voice")):
            runtime = server.get_profile(kind)
            assert (runtime["id"], runtime["model"]) == ("mixed-renderer", model)
            assert config[f"{prefix}_provider_id"] == runtime["id"]
            assert config[f"{prefix}_model"] == runtime["model"]
        providers = client.get("/api/providers").raise_for_status().json()["providers"]
        assert providers == config["providers"] == config["profiles"]
    print("PASS: automatic settings and runtime select the same capability-compatible models")

    configured_values = {}
    configured_catalog = [
        {**fixture_profiles[1], "enabled_models": ["voice", "scene", "other-scene"],
         "model_capabilities": {"voice": ["tts"], "scene": ["image"], "other-scene": ["image"]},
         "models": {"image": "scene", "tts": "voice"}},
    ]

    def configured_settings(*keys, **options):
        values = read_settings(*keys, **options)
        values.update({key: value for key, value in configured_values.items() if key in keys})
        if "profiles" in keys:
            values["profiles"] = configured_catalog
        return values

    with patch.object(server.store, "read_settings", side_effect=configured_settings):
        for stored_id, saved_model, expected in (
            ("mixed-renderer", "", "scene"),
            ("mixed-renderer::other-scene", "", "other-scene"),
            ("mixed-renderer::scene", "other-scene", "other-scene"),
            ("", "other-scene", "scene"),
        ):
            configured_values.update(active_image=stored_id, image_model=saved_model)
            runtime = server.get_profile("image")
            config = client.get("/api/settings").raise_for_status().json()
            assert runtime["id"] == config["active_image"] == config["image_provider_id"] == "mixed-renderer"
            assert runtime["model"] == config["image_model"] == expected
        configured_values.update(active_image="old-disabled-id", image_model="missing-model")
        config = client.get("/api/settings").raise_for_status().json()
        assert (config["image_provider_id"], config["image_model"]) == ("old-disabled-id", "missing-model")
        try:
            server.get_profile("image")
        except ValueError as exc:
            assert "API 配置不存在" in str(exc)
        else:
            raise AssertionError("invalid explicit selection must not fall back to another provider")
    print("PASS: saved model defaults and legacy combined references display the model used at runtime")

    # A concurrent settings change must not mix one provider revision with another's capabilities.
    original_profile = {
        "id": "snapshot-provider", "kind": "llm", "kinds": ["llm", "image"],
        "provider": "openai", "model": "caption", "models": {"image": "paint"},
        "enabled_models": ["caption", "paint"],
        "model_capabilities": {"caption": ["llm", "vision"], "paint": ["image"]},
    }
    changed_profile = {**original_profile, "model_capabilities": {"caption": ["llm"], "paint": ["image"]}}
    with patch.object(server.bridge, "list_profiles", side_effect=[[original_profile], [changed_profile]]) as read:
        selected = server.bridge.resolve_model("vision", "snapshot-provider::caption")
        assert selected["kind"] == "llm" and selected["model"] == "caption"
        assert read.call_count == 1
    with patch.object(server.bridge, "list_profiles", return_value=[original_profile]):
        assert server.bridge.resolve_model("image", "snapshot-provider")["model"] == "paint"
        try:
            server.bridge.resolve_model("image", "snapshot-provider::caption")
        except ValueError as error:
            assert "未启用对应能力" in str(error)
        else:
            raise AssertionError("a declared model cannot be reused for a different capability")
    assert original_profile["kind"] == "llm" and original_profile["model"] == "caption"
    print("PASS: explicit model resolution validates and projects one provider snapshot")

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
    confirmation_key = "studio_copy_review:" + project["id"]
    server.store.set_setting(confirmation_key, ["历史异常记录"])
    assert client.get(uri).raise_for_status().json()["project"]["copy_review"] == {}
    assert client.post(uri + "/shots/split", json={"mode": "paragraph"}).status_code == 409
    confirmed = client.post(uri + "/copy/confirm", json={"updated": changed["updated"], "similarity": 42}).raise_for_status().json()["project"]
    review = server.store.setting(confirmation_key)
    assert review == confirmed["copy_review"] and review["similarity"] == 42 and review["confirmed"]
    assert client.post(uri + "/shots/split", json={"mode": "paragraph", "text": "未经确认的稿件"}).status_code == 409

    submit_split = server.tasks.submit

    def submit_with_copy_edit(kind, work, **options):
        async def edit_and_run(token, update):
            latest = server.store.load(project["id"])
            latest.working_text = "在拆镜启动前保存的稿件"
            server.store.save(latest)
            return await work(token, update)

        return submit_split(kind, edit_and_run, **options)

    with patch.object(server.tasks, "submit", side_effect=submit_with_copy_edit):
        failed = result(client, client.post(uri + "/shots/split", json={"mode": "paragraph"}), "failed")
    assert "口播稿已修改" in failed["error"]
    assert client.get(uri).raise_for_status().json()["project"]["copy_review"] == {}

    restored = client.put(uri, json={"working_text": "分镜候选文案。"}).raise_for_status().json()["project"]
    assert restored["copy_review"] == review
    planned = result(client, client.post(uri + "/shots/split", json={"mode": "paragraph", "text": "  分镜候选文案。  "}))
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
    incomplete = root / "incomplete-import"
    incomplete.mkdir()
    source_image = incomplete / "first.png"
    shutil.copy2(imported["shots"][0]["image"], source_image)
    source_manifest = incomplete / "project.json"
    broken_copy = {"id": "old-incomplete-project", "title": "缺少录音的旧项目", "shots": [
        {"text": "先声明一张可用图片", "image": source_image.name},
        {"text": "再声明一段缺失录音", "audio": "missing-narration.wav"},
    ]}
    project_folders = {path.name for path in (server.store.root / "projects").iterdir()}
    for manifest_data, missing in (
        (broken_copy, "missing-narration.wav"),
        ({**broken_copy, "shots": broken_copy["shots"][:1], "bgm": "missing-bgm.wav"}, "missing-bgm.wav"),
        ({**broken_copy, "shots": broken_copy["shots"][:1], "width": -1}, "width 必须是正整数"),
    ):
        source_manifest.write_text(json.dumps(manifest_data, ensure_ascii=False), encoding="utf-8")
        refused = client.post("/api/projects/import-copy", json={"project_path": str(incomplete)})
        assert refused.status_code == 400 and missing in refused.json()["detail"]
        assert {path.name for path in (server.store.root / "projects").iterdir()} == project_folders
        assert set(incomplete.iterdir()) == {source_image, source_manifest}
        assert json.loads(source_manifest.read_text(encoding="utf-8")) == manifest_data

    history_copy = {**broken_copy, "shots": [{
        **broken_copy["shots"][0], "image_history": [None, {"path": "missing-old-image.png"}, {
            "path": source_image.name, "source": "legacy", "metadata": {"kept": True},
        }],
    }]}
    source_manifest.write_text(json.dumps(history_copy, ensure_ascii=False), encoding="utf-8")
    imported_history = client.post("/api/projects/import-copy", json={"project_path": str(incomplete)})
    [copied_shot] = imported_history.raise_for_status().json()["project"]["shots"]
    [copied_entry] = copied_shot["image_history"]
    assert copied_entry["path"] == copied_shot["image"] and copied_entry["source"] == "legacy"
    assert copied_entry["metadata"] == {"kept": True} and copied_entry["studio_input_hash"]
    assert Path(copied_shot["image"]).read_bytes() == source_image.read_bytes()
    assert json.loads(source_manifest.read_text(encoding="utf-8")) == history_copy

    import project_copy

    second_image = incomplete / "second.png"
    second_image.write_bytes(b"invalid image")
    import_data = {**broken_copy, "shots": [
        broken_copy["shots"][0],
        {"text": "复制后才发现图片损坏", "image": second_image.name},
    ]}
    source_manifest.write_text(json.dumps(import_data, ensure_ascii=False), encoding="utf-8")
    import_request = {"project_path": str(incomplete)}
    workspace = server.store.import_workspace()

    def published_imports():
        return {path.name for path in workspace.parent.iterdir() if path != workspace}

    def registered_projects():
        return {row["id"] for row in server.store.list_project_snapshots()}

    existing_folders, existing_projects = published_imports(), registered_projects()
    assert client.post("/api/projects/import-copy", json=import_request).status_code == 400
    assert published_imports() == existing_folders and registered_projects() == existing_projects
    assert not list(workspace.iterdir())
    assert second_image.read_bytes() == b"invalid image"
    shutil.copy2(source_image, second_image)

    real_copy = project_copy.managed_copy
    source_files = {path.name: path.read_bytes() for path in incomplete.iterdir()}
    for failure in (FileNotFoundError("fixture source disappeared"), PermissionError("fixture destination locked")):
        staged_files = []

        def fail_second_copy(source, directory, *, kind):
            if source == second_image:
                raise failure
            staged_files.append(Path(real_copy(source, directory, kind=kind)))
            return str(staged_files[-1])

        with patch.object(project_copy, "managed_copy", fail_second_copy):
            refused = client.post("/api/projects/import-copy", json=import_request)
        assert refused.status_code == 400 and str(failure) in refused.json()["detail"]
        assert len(staged_files) == 1 and not staged_files[0].exists()
        assert published_imports() == existing_folders and registered_projects() == existing_projects
        assert not list(workspace.iterdir())

    rename = Path.rename

    def fail_publish(path, target):
        if path.name == "assets" and path.is_relative_to(workspace):
            raise PermissionError("fixture final directory locked")
        return rename(path, target)

    with patch.object(Path, "rename", fail_publish):
        refused = client.post("/api/projects/import-copy", json=import_request)
    assert refused.status_code == 400 and "fixture final directory locked" in refused.json()["detail"]
    assert published_imports() == existing_folders and registered_projects() == existing_projects
    assert not list(workspace.iterdir())

    connect = server.store.connect

    @contextmanager
    def fail_import_commit():
        with connect() as connection:
            yield connection
            if connection.in_transaction and connection.total_changes:
                raise sqlite3.OperationalError("fixture import commit failure")

    with patch.object(server.store, "connect", fail_import_commit):
        refused = client.post("/api/projects/import-copy", json=import_request)
    assert refused.status_code == 503
    assert published_imports() == existing_folders and registered_projects() == existing_projects
    quarantined = set(workspace.glob("recovered-*"))
    assert len(quarantined) == 1 and any(next(iter(quarantined)).glob("images/*.png"))

    # Skip request cleanup to reproduce a process interruption after the final directory rename.
    with patch.object(server.store, "connect", fail_import_commit), patch.object(server.store, "recover_project_import"):
        refused = client.post("/api/projects/import-copy", json=import_request)
    assert refused.status_code == 503
    assert len(published_imports() - existing_folders) == 1 and registered_projects() == existing_projects
    server.store.recover_project_imports()
    assert published_imports() == existing_folders and registered_projects() == existing_projects
    recovered = set(workspace.glob("recovered-*"))
    assert len(recovered - quarantined) == 1
    server.store.recover_project_imports()
    assert set(workspace.glob("recovered-*")) == recovered

    with patch.object(server.store, "recover_project_import"):
        retry = client.post("/api/projects/import-copy", json=import_request).raise_for_status().json()["project"]
    assert published_imports() - existing_folders == registered_projects() - existing_projects == {retry["id"]}
    marker = workspace.parent / retry["id"] / ".studio-import-pending"
    assert marker.is_file()
    server.store.recover_project_imports()
    assert not marker.exists() and set(workspace.glob("recovered-*")) == recovered
    for shot in retry["shots"]:
        assert Path(shot["image"]).is_relative_to(workspace.parent / retry["id"])
        assert client.get(shot["image_url"]).status_code == 200
    assert {path.name: path.read_bytes() for path in incomplete.iterdir()} == source_files
    print("PASS: interrupted copy, decode, directory publish and commit failures recover without a partial registered project")

    export = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "drafts")}))
    latest = client.get(uri).raise_for_status().json()["project"]["latest_export"]
    assert latest == {"path": export["result"]["export_path"], "exists": True, "stale": False}
    out = Path(latest["path"])
    assert (out / "draft_content.json").is_file()

    previous_draft_root = server.store.setting("draft_root", "")
    saved_root = root / "saved-drafts"
    try:
        for stored, expected in ((f"  {saved_root}  ", saved_root), ("  ", server.store.root / "drafts")):
            server.store.set_setting("draft_root", stored)
            settings = client.get("/api/settings").raise_for_status().json()
            assert settings["draft_root"] == settings["jianying_draft_root"] == str(expected)
            job = result(client, client.post(uri + "/export/jianying", json={}))
            assert Path(job["result"]["export_path"]).is_relative_to(expected)
        explicit_root = root / "explicit-drafts"
        job = result(client, client.post(uri + "/export", json={"draft_root": f"  {explicit_root}  "}))
        assert Path(job["result"]["export_path"]).is_relative_to(explicit_root)
        invalid = result(client, client.post(uri + "/export", json={"draft_root": "  "}), "failed")
        assert "配置剪映草稿根目录" in invalid["error"]
    finally:
        server.store.set_setting("draft_root", previous_draft_root)
    print("PASS: settings and export use the same default draft directory and preserve explicit overrides")

    client.put(uri, json={"bgm_mode": "auto_reference", "bgm_volume": 0}).raise_for_status()
    failed = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "zero-bgm")}), "failed")
    assert "配乐增益为 0" in failed["error"] and not (root / "zero-bgm").exists()
    print("PASS: source copy, managed media, draft export and BGM preflight")

    def listed_export_blockers():
        projects = client.get("/api/projects").raise_for_status().json()["projects"]
        return next(project["export_blockers"] for project in projects if project["id"] == imported["id"])

    legacy_bgm = str(server.store.root / "missing-old-bgm.wav")
    assert listed_export_blockers() == ["背景音乐增益为 0"]
    for path, expected in (
        ("", ["背景音乐文件丢失"]),
        (legacy_bgm, ["背景音乐文件丢失", "背景音乐增益为 0"]),
    ):
        client.put(uri, json={"bgm_mode": "custom", "bgm": path, "bgm_volume": 0}).raise_for_status()
        assert listed_export_blockers() == expected
        failed = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "missing-bgm")}), "failed")
        expected_error = "配乐增益为 0" if path else "自定义背景音乐不可用"
        assert expected_error in failed["error"] and not (root / "missing-bgm").exists()

    # Disabling BGM ignores its missing legacy file without destroying the setting.
    client.put(uri, json={"bgm_mode": "none", "bgm": legacy_bgm}).raise_for_status()
    result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "no-bgm")}))
    reread = client.get(uri).raise_for_status().json()["project"]
    assert reread["bgm"] == legacy_bgm and not reread["latest_export"]["stale"]
    assert not listed_export_blockers()
    print("PASS: disabled legacy BGM does not block export or erase its setting")

    previous_exports = server.store.load(imported["id"]).exports
    edited_size = reread["subtitle_size"] + 1
    original_save = server.store.save
    concurrent_edits = []

    def save_with_concurrent_edit(project, **kwargs):
        if project.id == imported["id"] and len(project.exports) == len(previous_exports) + 1 and not concurrent_edits:
            head = server.store.load(project.id)
            head.subtitle_size = edited_size
            original_save(head)
            concurrent_edits.append(head.subtitle_size)
        return original_save(project, **kwargs)

    with patch.object(server.store, "save", side_effect=save_with_concurrent_edit), \
         patch.object(server, "build_draft", wraps=server.build_draft) as draft_builder:
        job = result(client, client.post(uri + "/export/jianying", json={"draft_root": str(root / "conflicting-export")}))
    assert concurrent_edits == [edited_size] and draft_builder.call_count == 1
    export_path = job["result"]["export_path"]
    assert (Path(export_path) / "draft_content.json").is_file()
    latest_project = client.get(uri).raise_for_status().json()["project"]
    assert latest_project["subtitle_size"] == edited_size
    assert latest_project["latest_export"] == {"path": export_path, "exists": True, "stale": True}
    history = server.store.load(imported["id"]).exports
    assert history[:-1] == previous_exports and history[-1]["path"] == export_path
    print("PASS: draft export retries registration without rebuilding or discarding concurrent edits")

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
    assert aligned["working_text"] == "\n".join(row["text"] for row in cue_rows)
    response = client.post("/api/tools/subtitle/match-project", data={"project_id": timeline["id"], "cues": json.dumps([{ "text": "超时", "start_us": 5_000_000, "end_us": 7_000_000}])})
    assert response.status_code == 400
    assert client.get(f"/api/projects/{timeline['id']}").json()["project"]["updated"] == aligned["updated"]
    print("PASS: timeline intersections, relative timestamps, stale cue removal and atomic rejection")

    matched = create(client, {"title": "Audio duration"})
    preview_cues = [{**cue, "text": cue["text"] * 8} for cue in cue_rows]
    request = {"asr_result": {"duration_us": 6_000_000}, "cues": preview_cues}
    plan = client.post("/api/whisper/align-preview", json={
        **request, "project_id": matched["id"],
    }).raise_for_status().json()
    assert plan["create_new"] and len(plan["plan"]) == 2
    limited = client.post("/api/whisper/align-preview", json={
        **request, "project_id": matched["id"], "max_shots": 1,
    }).raise_for_status().json()
    assert limited["create_new"] and len(limited["plan"]) == 1
    assert limited["plan"][0]["start_us"] == 0 and limited["plan"][0]["end_us"] == 6_000_000
    existing = client.post("/api/whisper/align-preview", json={
        **request, "project_id": timeline["id"], "max_shots": 1,
    }).raise_for_status().json()
    assert not existing["create_new"] and len(existing["plan"]) == len(aligned["shots"])
    assert existing["plan"][0]["start_us"] == 0 and existing["plan"][-1]["end_us"] == 6_000_000
    assert client.get(f"/api/projects/{matched['id']}").json()["project"]["updated"] == matched["updated"]
    assert client.get(f"/api/projects/{timeline['id']}").json()["project"]["updated"] == aligned["updated"]
    print("PASS: legacy alignment preview preserves existing shots and applies limits only to new shots")

    # Audio beyond the final cue is retained by project matching.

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

    merge_started = threading.Event()
    finish_merge = threading.Event()
    align_audio = server.apply_alignment_plan_to_project

    def wait_for_storyboard_edit(*args, **kwargs):
        merge_started.set()
        assert finish_merge.wait(5)
        return align_audio(*args, **kwargs)

    with patch.object(server, "apply_alignment_plan_to_project", wait_for_storyboard_edit):
        with sample_wav.open("rb") as audio:
            queued = client.post("/api/tools/subtitle/match-project", files={"file": ("sample.wav", audio, "audio/wav")}, data={
                "project_id": matched["id"], "background": "true",
                "cues": json.dumps([{"start_us": 0, "end_us": 200_000, "text": "并发匹配"}]),
            })
        assert merge_started.wait(5)
        try:
            marker_edit = server.store.load(matched["id"])
            marker_edit.storyboard_mode = "economy_paragraph"
            marker_edit.storyboard_text_hash = server.digest("更新过的分镜标记")
            server.store.save(marker_edit)
        finally:
            finish_merge.set()
        merged = result(client, queued)["result"]["project"]
    assert merged["storyboard_mode"] == marker_edit.storyboard_mode
    assert merged["storyboard_text_hash"] == marker_edit.storyboard_text_hash
    assert merged["shots"][0]["audio_source"] == "whisper_local"
    print("PASS: matching audio merges cues without overwriting an unrelated storyboard update")

    # Both old and new alignment routes reject invalid plans before slicing.
    before = server.store.load(matched["id"]).updated
    for bad_plan in (
        [{**row, "index": 9}], [{**row, "end_us": true_duration + 1}],
        [{**row, "start_us": -1}], [row, None],
    ):
        for endpoint in ("/api/whisper/align-apply", alignment_uri):
            invalid = client.post(endpoint, json={
                "project_id": matched["id"], "src_path": str(upload), "plan": bad_plan,
            })
            assert invalid.status_code == 400, (endpoint, bad_plan, invalid.text)
    bad_shift = client.post(alignment_uri, json={"src_path": str(upload), "plan": [{
        "index": 0, "start_us": 0, "start": 0.5, "end_us": 1_000_000,
        "cues": [{"end_us": 900_000, "text": "缺少字幕起点"}],
    }]})
    assert bad_shift.status_code == 400 and "字幕时间无效" in bad_shift.json()["detail"]
    broken_recording = upload.with_name("invalid-recording.wav")
    broken_recording.write_bytes(b"fixture audio could not be decoded")
    for endpoint in ("/api/whisper/align-apply", alignment_uri):
        invalid = client.post(endpoint, json={
            "project_id": matched["id"], "src_path": str(broken_recording), "plan": [row],
        })
        assert invalid.status_code == 400 and "无法读取录音时长" in invalid.json()["detail"]
    assert server.store.load(matched["id"]).updated == before
    print("PASS: both alignment routes reject malformed rows, indices, source bounds and unreadable audio")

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

    start_us = 65_432
    comparison_cues = client.post("/api/tools/subtitle/resegment", json={
        "max_chars": max(6, int(short["subtitle_max_chars"] or 9)),
        "cues": [{"start_us": start_us, "end_us": start_us + 100_000, "text": short["shots"][0]["text"]}],
    }).raise_for_status().json()["cues"]
    assert [(cue["start_us"] - start_us, cue["end_us"] - start_us, cue["text"]) for cue in comparison_cues] == [
        (cue["start_us"], cue["end_us"], cue["text"]) for cue in subtitles
    ]
    assert all(cue["provenance"] == "resegmented" for cue in comparison_cues)
    assert all(cue["provenance"] == "tts_auto" for cue in subtitles)

    punctuation_project = create(client, {"working_text": "！？", "shots": [{"text": "！？"}]})
    with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
        server.API, "__init__", lambda *a, **k: None
    ), patch.object(server.API, "synthesize", short_audio):
        punctuation_job = result(client, client.post(f"/api/projects/{punctuation_project['id']}/audio/tts"))
    [punctuation_cue] = punctuation_job["result"]["project"]["shots"][0]["subtitles"]
    assert (punctuation_cue["start_us"], punctuation_cue["end_us"], punctuation_cue["text"]) == (0, 100_000, "！？")
    print("PASS: estimated timing matches across subtitle routes and keeps punctuation-only cues")

    # A rejected render may change status, but must leave all prior media fields intact.
    short_route = f"/api/projects/{short['id']}"
    saved_audio_fields = ("audio", "duration_us", "subtitles", "audio_hash", "audio_history")
    for incomplete in (
        {"path": str(sample_wav), "duration_us": 200_000},
        {"path": str(sample_wav), "duration_us": 200_000, "input_hash": "invalid-cue",
         "subtitles": [{"start_us": 0, "end_us": 300_000, "text": "越过音频结尾"}]},
    ):
        async def bad_audio(*_args, **_kwargs):
            return incomplete

        with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
            server.API, "__init__", lambda *a, **k: None
        ), patch.object(server.API, "synthesize", bad_audio):
            failed_tts = result(client, client.post(short_route + "/audio/tts", json={
                "shot_ref": tts_shot["id"],
            }), "failed")
        assert not failed_tts.get("unadopted")
        retained = client.get(short_route).raise_for_status().json()["project"]["shots"][0]
        assert retained["status"] == "配音失败"
        assert {key: retained[key] for key in saved_audio_fields} == {key: tts_shot[key] for key in saved_audio_fields}
    @contextmanager
    def fail_project_writes(check):
        class FaultyProjectConnection(sqlite3.Connection):
            def execute(self, sql, parameters=()):
                if sql.startswith("INSERT OR REPLACE INTO projects"):
                    check(json.loads(parameters[3]))
                return super().execute(sql, parameters)

        def connection_factory():
            connection = sqlite3.connect(server.store.db, timeout=15, factory=FaultyProjectConnection)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            return connection

        with patch.object(server.store, "connect", side_effect=connection_factory):
            yield

    failed_tts_writes = []

    def fail_staged_tts_write(payload):
        if payload["id"] == short["id"] and payload["shots"][0]["audio"] == str(sample_wav):
            failed_tts_writes.append(payload["id"])
            raise sqlite3.OperationalError("fixture TTS project write failure")

    async def valid_uncommitted_audio(*_args, **_kwargs):
        return {**await short_audio(), "path": str(sample_wav)}

    with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
        server.API, "__init__", lambda *a, **k: None
    ), patch.object(server.API, "synthesize", valid_uncommitted_audio), fail_project_writes(fail_staged_tts_write):
        failed_tts = result(client, client.post(short_route + "/audio/tts", json={"shot_ref": tts_shot["id"]}), "failed")
    assert len(failed_tts_writes) == 1 and "fixture TTS project write failure" in failed_tts["error"]
    preserved = client.get(short_route).raise_for_status().json()["project"]["shots"][0]
    assert preserved["status"] == "配音失败"
    assert {key: preserved[key] for key in saved_audio_fields} == {key: tts_shot[key] for key in saved_audio_fields}
    print("PASS: TTS validation and write failures preserve prior audio, duration, subtitles and history")

    audio_parts = ["第一镜配音。", "第二镜配音。", "第三镜配音。", "第四镜配音。"]
    mixed_tts = create(client, {"working_text": "".join(audio_parts), "shots": [
        {"text": part} for part in audio_parts
    ]})
    mixed_tts_route = f"/api/projects/{mixed_tts['id']}"
    audio_attempts = []

    async def partial_tts(_api, narration, _voice, _speed, directory, scope, **_kwargs):
        audio_attempts.append(narration)
        path = Path(directory) / (scope.split("/")[-1] + ".wav")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_wav, path)
        info = {**await short_audio(), "path": str(path)}
        if narration == audio_parts[0]:
            info.pop("input_hash")
        return info

    failed_batch_writes = []

    def fail_batch_audio_write(payload):
        if payload["id"] == mixed_tts["id"]:
            for index in (1, 3):
                shot = payload["shots"][index]
                if shot["audio"] or shot["status"] == "配音失败":
                    failed_batch_writes.append(index)
                    raise sqlite3.OperationalError("fixture batch audio project write failure")

    with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
        server.API, "__init__", lambda *a, **k: None
    ), patch.object(server.API, "synthesize", partial_tts), fail_project_writes(fail_batch_audio_write):
        mixed_tts_job = result(client, client.post(mixed_tts_route + "/audio/batch"))
    mixed_outcome = mixed_tts_job["result"]
    assert audio_attempts == audio_parts and failed_batch_writes == [1, 1, 3, 3]
    assert mixed_outcome["generated"] == 1 and len(mixed_outcome["errors"]) == 3
    assert "input_hash" in mixed_outcome["errors"][0]
    assert all("未能保存失败状态" in error for error in mixed_outcome["errors"][1:])
    committed = client.get(mixed_tts_route).raise_for_status().json()["project"]
    assert mixed_outcome["project"]["updated"] == committed["updated"]
    first_audio, second_audio, third_audio, fourth_audio = committed["shots"]
    assert all(not row["audio"] and not row["audio_history"] for row in (first_audio, second_audio, fourth_audio))
    assert first_audio["status"] == "配音失败"
    for index in (1, 3):
        assert committed["shots"][index]["status"] == mixed_tts["shots"][index]["status"]
    assert third_audio["audio"] and third_audio["audio_history"] and not mixed_tts_job.get("unadopted")
    print("PASS: TTS batches continue after a failed shot and an unsaved failure status")

    # Saved media remains linked until the user confirms adoption or generates new input.
    opened = client.get(f"/api/projects/{imported['id']}").raise_for_status().json()["project"]
    route = f"/api/projects/{opened['id']}"
    first = opened["shots"][0]
    assert client.put(f"{route}/shots/{first['id']}", json={"crop": [0, 1, 1, 0]}).status_code == 400
    manual_media = create(client, {"working_text": "手工素材测试", "shots": [{"text": "手工素材测试"}]})
    manual_route = f"/api/projects/{manual_media['id']}"
    manual_shot = manual_route + f"/shots/{manual_media['shots'][0]['id']}"
    with Path(first["image"]).open("rb") as image:
        new_image = client.post(manual_shot + "/upload-image", files={"file": ("sample.png", image, "image/png")})
    expected_image = new_image.raise_for_status().json()["project"]["shots"][0]
    with sample_wav.open("rb") as audio:
        new_audio = client.post(manual_shot + "/upload-audio", files={"file": ("sample.wav", audio, "audio/wav")})
    expected_audio = new_audio.raise_for_status().json()["project"]["shots"][0]

    for kind, expected in (("image", expected_image), ("audio", expected_audio)):
        restored_media = client.post(manual_shot + "/restore-history", json={
            "kind": kind, "path": expected[kind],
        }).raise_for_status().json()["project"]["shots"][0]
        assert restored_media[kind] == expected[kind]
        assert restored_media[f"{kind}_hash"] == expected[f"{kind}_hash"]
        if kind == "audio":
            assert restored_media["duration_us"] == expected["duration_us"]
            assert restored_media["subtitles"] == expected["subtitles"]
    # Existing history may omit optional data or include multiple records for one path.
    legacy_project = server.store.load(manual_media["id"])
    legacy_shot = legacy_project.shots[0]
    legacy_shot.audio_history.append({"path": legacy_shot.audio, "source": "legacy"})
    server.store.save(legacy_project)
    legacy_media = client.post(manual_shot + "/restore-history", json={
        "kind": "audio", "path": expected_audio["audio"],
    }).raise_for_status().json()["project"]["shots"][0]
    assert legacy_media["duration_us"] == expected_audio["duration_us"]
    assert legacy_media["audio_hash"] == "" and legacy_media["subtitles"] == []
    assert legacy_media["audio_source"] == "legacy"
    print("PASS: history restores material hashes and keeps fallback for older entries")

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

    # The API reports the committed project even when the derived mirror is locked.
    baseline = create(client, {"title": "Committed mirror"})
    baseline_id = baseline["id"]
    baseline_route = f"/api/projects/{baseline_id}"
    project = server.store.load(baseline_id)
    saved_mirror = server.store.project_dir(project) / "project.json"
    baseline_bytes = saved_mirror.read_bytes()
    settings_key = f"project_llm:{baseline_id}"
    with patch.object(server.bridge, "atomic_json", side_effect=PermissionError("fixture mirror lock")) as write:
        with patch.object(server, "_prepare_project_llm", lambda p, _: setattr(p, "_pending_llm_model", "fixture-model")):
            pending = client.put(baseline_route, json={"title": "Retry after mirror lock"}).raise_for_status().json()["project"]
    assert write.call_count == 4
    assert saved_mirror.read_bytes() == baseline_bytes
    assert pending["title"] == "Retry after mirror lock" and pending["mirror_sync_pending"] is True
    assert client.get(baseline_route).raise_for_status().json()["project"] == pending
    assert server.store.setting(settings_key) == "fixture-model"

    imported_pending = client.post("/api/projects/import-copy", json={"project_path": str(saved_mirror)})
    assert imported_pending.raise_for_status().json()["project"]["title"] == "Retry after mirror lock（副本）"
    project = server.store.load(baseline_id)
    server.store.save(project)
    committed = client.get(baseline_route).raise_for_status().json()["project"]
    assert committed["title"] == "Retry after mirror lock"
    assert json.loads(saved_mirror.read_text(encoding="utf-8"))["updated"] == committed["updated"]
    assert server.store.setting(settings_key) == "fixture-model"
    assert not committed.get("mirror_sync_pending")
    print("PASS: a locked mirror leaves SQLite committed, reports pending, imports the committed snapshot and retries")

    # A rollback at transaction exit must leave recovery able to rebuild from SQLite.
    connect = server.store.connect

    @contextmanager
    def fail_before_commit():
        with connect() as connection:
            yield connection
            raise sqlite3.OperationalError("fixture rollback before commit")

    project.title = "Uncommitted mirror"
    project._pending_llm_model = "uncommitted-model"
    with patch.object(server.store, "connect", fail_before_commit), patch.object(
        server.store, "_publish_project_mirror", wraps=server.store._publish_project_mirror
    ) as publish:
        try:
            server.store.save(project)
        except sqlite3.OperationalError as error:
            assert str(error) == "fixture rollback before commit"
        else:
            raise AssertionError("expected transaction rollback")
        publish.assert_not_called()
    assert client.get(baseline_route).raise_for_status().json()["project"] == committed
    assert server.store.setting(settings_key) == "fixture-model"
    assert json.loads(saved_mirror.read_text(encoding="utf-8")) == server.store.load(baseline_id).snapshot()
    first_mirror = saved_mirror.read_bytes()
    project = server.store.load(baseline_id)
    project.title = "Committed before interruption"
    with patch.object(server.store, "_publish_project_mirror"):
        server.store.save(project)
    assert saved_mirror.read_bytes() == first_mirror
    server.store.repair_project_mirrors()
    assert json.loads(saved_mirror.read_text(encoding="utf-8")) == project.snapshot()
    backups = set(saved_mirror.parent.glob("project.recovery-*.json"))
    server.store.repair_project_mirrors()
    assert set(saved_mirror.parent.glob("project.recovery-*.json")) == backups
    print("PASS: rollback does not publish and startup recovery is idempotent")

    publish = server.store._publish_project_mirror
    started, release_mirror = threading.Event(), threading.Event()

    def delay_old_publish(pid):
        if threading.current_thread() is not threading.main_thread():
            started.set()
            assert release_mirror.wait(5)
        publish(pid)

    project.title = "Older commit"
    with patch.object(server.store, "_publish_project_mirror", delay_old_publish), ThreadPoolExecutor(max_workers=1) as pool:
        older = pool.submit(server.store.save, project)
        try:
            assert started.wait(5)
            newest = server.store.load(baseline_id)
            newest.title = "Newest commit"
            server.store.save(newest)
        finally:
            release_mirror.set()
        older.result(timeout=5)
    assert json.loads(saved_mirror.read_text(encoding="utf-8")) == newest.snapshot()
    saved_mirror.rename(saved_mirror.with_name("fixture-mirror-backup.json"))
    imported_missing = client.post("/api/projects/import-copy", json={"project_path": str(saved_mirror)})
    assert imported_missing.raise_for_status().json()["project"]["title"] == "Newest commit（副本）"
    server.store.repair_project_mirrors()
    missing_mirror = server.store.root / "projects" / server.uid() / "project.json"
    orphan = client.post("/api/projects/import-copy", json={"project_path": str(missing_mirror)})
    assert orphan.status_code == 400 and "没有已保存" in orphan.json()["detail"]
    print("PASS: delayed publication, missing-mirror import and refusal of unregistered sources")

    # Read-only mirror recovery preserves malformed bytes before rewriting the snapshot.
    mirror = server.store.project_dir(server.store.load(gap_project["id"])) / "project.json"
    mirror.write_bytes(b"unfinished mirror\n")
    server.store.repair_project_mirrors()
    assert json.loads(mirror.read_text(encoding="utf-8"))["id"] == gap_project["id"]
    assert any(entry.read_bytes() == b"unfinished mirror\n" for entry in mirror.parent.glob("project.recovery-*.json"))
    prior_tasks = server.store.root / "isolated-task-journal"
    task_ids = {status: server.uid() for status in ("queued", "running", "cancelling", "succeeded", "cancelled")}
    for status, task_id in task_ids.items():
        server.atomic_json(prior_tasks / f"{task_id}.json", {"id": task_id, "created": server.now(), "status": status})
    journal = server.bridge.TaskManager(prior_tasks)
    journal.recover()
    assert {status: journal.get(task_id)["status"] for status, task_id in task_ids.items()} == {
        "queued": "interrupted", "running": "interrupted", "cancelling": "interrupted",
        "succeeded": "succeeded", "cancelled": "cancelled",
    }
    print("PASS: preserve and reconcile a corrupt mirror; interrupted task is not retried")

    async def verify_terminal_record():
        observed = []
        with ThreadPoolExecutor(max_workers=1) as reader:
            class Failure(Exception):
                def __str__(self):
                    observed.append(reader.submit(journal.get, task_id).result(timeout=5))
                    return "测试任务失败"

            async def fail_task(_token, _update):
                raise Failure()

            task_id = journal.submit("failure-regression", fail_task)["id"]
            await asyncio.sleep(0)

        assert observed and all(row["status"] == "running" for row in observed), observed
        terminal = journal.get(task_id)
        assert terminal["status"] == "failed" and terminal["error"] == "测试任务失败"
        assert terminal["message"] == "失败：测试任务失败"
        assert server.bridge.TaskManager(prior_tasks).get(task_id) == terminal

    asyncio.run(verify_terminal_record())
    print("PASS: polling observes an active task until the complete failure record is published")

    # A known cover image exercises the local first-frame export with no provider request.
    working = client.get(route).raise_for_status().json()["project"]
    cover = server.store.project_dir(server.store.load(working["id"])) / "cover" / "cover.png"
    cover.parent.mkdir(exist_ok=True)
    shutil.copy2(working["shots"][0]["image"], cover)
    opener = client.put(route + "/cover/selection", json={"first_frame": True, "updated": working["updated"]}).raise_for_status().json()["project"]
    assert opener["cover_first_frame"] and opener["cover_history"][0]["id"] == "legacy"
    cover_setting = "studio_cover:" + working["id"]
    broken_history = [None, {"id": "legacy"}, {"id": "unused", "path": 17}, {
        "id": "legacy", "path": str(cover), "config": ["无效的历史配置"], "created": "legacy-created",
    }]
    mixed_cover_state = {"history": broken_history, "active": "legacy", "first_frame": True}
    server.store.set_setting(cover_setting, mixed_cover_state)
    cover_snapshot = client.get(route).raise_for_status().json()["project"]
    assert cover_snapshot["cover_history"] == [{**broken_history[-1], "config": {}}]
    assert cover_snapshot["cover_image"] == str(cover) and cover_snapshot["cover_config"] == {}
    assert cover_snapshot["cover_first_frame"]
    assert server.store.setting(cover_setting) == mixed_cover_state
    exported = result(client, client.post(route + "/export/jianying", json={"draft_root": str(root / "first-frame")}))["result"]
    assert exported["project"]["latest_export"]["stale"] is False
    content = json.loads((Path(exported["export_path"]) / "draft_content.json").read_text(encoding="utf-8"))
    segments = next(track["segments"] for track in content["tracks"] if track["name"] == "画面")
    assert len(segments) == 2 and segments[0]["target_timerange"] == {"start": 0, "duration": round(1e6 / opener["fps"])}
    assert content["duration"] == true_duration
    titled = client.post(route + "/preview-frame", json={"title_template_version": 1, "hook_title_enabled": True, "hook_title": "字幕标题实测"})
    untitled = client.post(route + "/preview-frame", json={"title_template_version": 1, "hook_title_enabled": False})
    assert titled.status_code == untitled.status_code == 200 and titled.content != untitled.content
    print("PASS: optional first frame with preserved audio duration, shared title preview")

    switched_cover = cover.with_name("switch-fixture.png")
    shutil.copy2(cover, switched_cover)
    current_cover_state = server._cover_state
    switched = []

    def switch_cover_after_first_read(project):
        state = current_cover_state(project)
        if project.id == working["id"] and not switched:
            switched.append(project.id)
            new_state = {**state, "active": "switch-fixture", "history": [
                *state["history"], {"id": "switch-fixture", "path": str(switched_cover), "config": {}},
            ]}
            server.store.set_setting("studio_cover:" + project.id, new_state)
        return state

    with patch.object(server, "_cover_state", switch_cover_after_first_read):
        raced_export = result(client, client.post(route + "/export/jianying", json={"draft_root": str(root / "cover-race")}))
    raced_project = raced_export["result"]["project"]
    assert switched and raced_project["cover_image"] == str(switched_cover)
    assert raced_project["latest_export"]["stale"] is True
    assert client.get(route).raise_for_status().json()["project"]["latest_export"]["stale"] is True
    print("PASS: a cover changed during export marks the earlier draft stale")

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

    audio_project_route = f"/api/projects/{short['id']}"
    invoked.clear()
    release.clear()

    async def delayed_tts(_api, _text, _voice, _speed, directory, _scope, **_kwargs):
        invoked.set()
        assert await asyncio.to_thread(release.wait, 5)
        path = Path(directory) / f"{server.uid()}-candidate.wav"
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_wav, path)
        return {**await short_audio(), "path": str(path)}

    with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
        server.API, "__init__", lambda *a, **k: None
    ), patch.object(server.API, "synthesize", delayed_tts):
        queued = client.post(audio_project_route + "/audio/tts", json={"shot_ref": short["shots"][0]["id"]})
        assert invoked.wait(5)
        edited = client.put(audio_project_route, json={"book_name": "生成配音期间修改"}).raise_for_status().json()["project"]
        release.set()
        assert result(client, queued, "failed")["unadopted"]
    [audio_option] = client.get(audio_project_route + "/unadopted-media").raise_for_status().json()["items"]
    assert audio_option["kind"] == "audio" and audio_option["shot_id"] == short["shots"][0]["id"]
    adopted = client.post(audio_project_route + "/unadopted-media", json={
        **audio_option, "updated": edited["updated"],
    }).raise_for_status().json()["project"]
    adopted_shot = adopted["shots"][0]
    assert adopted["book_name"] == "生成配音期间修改" and adopted_shot["audio"] == audio_option["path"]
    assert adopted_shot["duration_us"] == 100_000 and adopted_shot["subtitles"]
    assert adopted_shot["audio_history"][-1]["path"] == audio_option["path"]
    print("PASS: concurrent TTS candidate is adoptable with its duration, subtitles and history")

    async def delayed_invalid_tts(*args, **kwargs):
        return {**await delayed_tts(*args, **kwargs),
                "subtitles": [{"start_us": 0, "end_us": 200_000, "text": "超出音频"}]}

    for provider, valid in ((delayed_invalid_tts, False), (delayed_tts, True)):
        invoked.clear()
        release.clear()
        with patch.object(server, "get_tts_profile", lambda *_: {}), patch.object(
            server.API, "__init__", lambda *a, **k: None
        ), patch.object(server.API, "synthesize", provider):
            queued = client.post(audio_project_route + "/audio/tts", json={"shot_ref": adopted_shot["id"]})
            assert invoked.wait(5)
            task_id = queued.json()["task_id"]
            client.post(f"/api/tasks/{task_id}/cancel").raise_for_status()
            release.set()
            cancelled = result(client, queued, "cancelled")
        assert bool(cancelled.get("unadopted")) == valid
        candidates = client.get(audio_project_route + "/unadopted-media").raise_for_status().json()["items"]
        assert [item["task_id"] for item in candidates] == ([task_id] if valid else [])
        saved = client.get(audio_project_route).raise_for_status().json()["project"]["shots"][0]
        assert saved["audio"] == adopted_shot["audio"]
    print("PASS: cancelled TTS preserves only valid completed media as a candidate")

    # Release one batch image after preview, apply audio while other images are running,
    # then drain the two queued single-shot requests in order.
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

    old_whisper = {"whisper_url": "http://127.0.0.1:11001", "whisper_model": "old-fixture"}
    new_whisper = {"whisper_url": "http://127.0.0.1:11002", "whisper_model": "new-fixture"}
    actual_read_setting = server.store.setting
    actual_read_settings = server.store.read_settings
    saved_whisper = actual_read_settings(*old_whisper)
    observed_whisper = []

    def read_then_change_field(key, *args, **kwargs):
        value = actual_read_setting(key, *args, **kwargs)
        if key == "whisper_url":
            server.store.write_settings(new_whisper)
        return value

    def read_then_change_snapshot(*keys, **kwargs):
        values = actual_read_settings(*keys, **kwargs)
        if old_whisper.keys() <= set(keys):
            server.store.write_settings(new_whisper)
        return values

    async def capture_whisper(*args, **kwargs):
        observed_whisper.append((kwargs["base_url"], kwargs["model"]))
        return await recognition_fixture(*args, **kwargs)

    with patch.object(server.store, "setting", side_effect=read_then_change_field), patch.object(
        server.store, "read_settings", side_effect=read_then_change_snapshot
    ), patch.object(server, "transcribe_local_whisper_chunked", capture_whisper):
        for endpoint, model in (
            ("/api/whisper/transcribe", ""), (parallel_path + "/audio/align-upload", ""),
            (parallel_path + "/audio/align-upload", "override-fixture"),
        ):
            server.store.write_settings(old_whisper)
            with sample_wav.open("rb") as audio:
                queued = client.post(endpoint, data={"calibration_mode": "none", "model": model},
                                     files={"file": ("sample.wav", audio, "audio/wav")})
            result(client, queued)
    assert observed_whisper == [
        (old_whisper["whisper_url"], old_whisper["whisper_model"]),
        (old_whisper["whisper_url"], old_whisper["whisper_model"]),
        (old_whisper["whisper_url"], "override-fixture"),
    ]
    server.store.write_settings({key: saved_whisper.get(key, "") for key in old_whisper})
    print("PASS: Whisper tasks consistently capture the URL and model while preserving an explicit override")

    calibration_calls.clear()
    with patch.object(server, "transcribe_local_whisper_chunked", recognition_fixture), patch.object(
        server, "calibrate_cues_llm", capture_calibration
    ):
        for endpoint in (
            "/api/whisper/transcribe", "/api/tools/subtitle/transcribe", parallel_path + "/audio/align-upload",
        ):
            with sample_wav.open("rb") as audio:
                queued = client.post(endpoint, data={"cal_mode": "llm", "llm_model": spec},
                                     files={"file": ("sample.wav", audio, "audio/wav")})
            result(client, queued)
    assert [(profile, model) for profile, model, _ in calibration_calls] == [(profiles[1]["id"], "second-2")] * 3
    print("PASS: all transcription and alignment routes pass the same resolved calibration model")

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
        assert applied_project["shots"][0]["image"]
        assert not any(force for _, force in starts)

        open_rest.set()
        assert result(client, batch)["result"]["generated"] == 3
        wait_until(lambda: (shot_ids[0], True) in starts)
        assert (shot_ids[1], True) not in starts
        open_singles[0].set()
        assert result(client, single)["result"]["generated"] == 1
        wait_until(lambda: (shot_ids[1], True) in starts)
        open_singles[1].set()
        final = result(client, second)["result"]["project"]
        assert all(shot["image"] and shot["audio"] and shot["subtitles"] for shot in final["shots"])
        assert [shot_id for shot_id, force in starts if force] == shot_ids[:2]

        alignment = preview()
        client.put(f"{parallel_path}/shots/{shot_ids[1]}", json={"narration": "这里是修改过的镜头文案。"}).raise_for_status()
        assert client.post(parallel_path + "/audio/apply-alignment", json=alignment).status_code == 409
    print("PASS: live image writes and WAV alignment coexist, preview survives image writes, targeted FIFO/dedup/cancel and stale narration rejection")

    # Editing the cut point in the browser updates both submitted time fields.
    rebase = create(client, {"working_text": "对齐原文", "shots": [{"text": "对齐原文"}]})
    rebase_route = f"/api/projects/{rebase['id']}"
    plan = [{
        "index": 0, "start_us": 0, "end_us": 4_000_000, "shot_text": "对齐原文",
        "matched_text": "对齐原文",
        "cues": [{"start_us": 1_500_000, "end_us": 2_100_000, "text": "对齐原文"}],
    }]
    with patch.object(server, "transcribe_local_whisper_chunked", recognition_fixture), patch.object(
        server, "plan_shot_alignment", return_value=plan
    ):
        with sample_wav.open("rb") as audio:
            uploaded = client.post(rebase_route + "/audio/align-upload",
                                   files={"file": ("sample.wav", audio, "audio/wav")},
                                   data={"calibration_mode": "none"})
        preview_job = result(client, uploaded)
    original = preview_job["result"]
    row = {**original["alignments"][0], "start_us": 500_000, "start": 0.5, "confirmed": True}
    applied = result(client, client.post(rebase_route + "/audio/apply-alignment", json={
        "session_id": original["session_id"], "preview_task_id": preview_job["id"],
        "project_updated": original["project_updated"], "alignments": [row],
    }))["result"]["project"]["shots"][0]
    assert Path(applied["audio"]).is_file()
    [cue] = applied["subtitles"]
    assert (cue["start_us"], cue["end_us"], cue["text"]) == (1_000_000, 1_600_000, "对齐原文"), cue
    print("PASS: editing a preview cut point preserves the subtitle's original recording position")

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

    write_candidate = server.bridge.atomic_json
    injected_old_row = []

    def inject_old_candidate_row(path, payload):
        if path.parent.name == "studio-candidates" and not injected_old_row:
            injected_old_row.append(path)
            payload["before"]["shots"].append(None)
            payload["candidate"]["shots"].append(None)
        write_candidate(path, payload)

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(
        server.API, "image", candidate_fixture
    ), patch.object(server.bridge, "atomic_json", side_effect=inject_old_candidate_row):
        batch_conflicts = client.post(candidate_route + "/shots/batch-images", json={"concurrency": 2})
        assert started.wait(5)
        for shot in candidate_project["shots"]:
            client.put(f"{candidate_route}/shots/{shot['id']}", json={"image_prompt": "后来改过的画面"}).raise_for_status()
        release.set()
        batch_job = result(client, batch_conflicts)
        assert sorted(batch_job["result"]["retained"]) == [1, 2, 3]
    for _ in range(101):
        later_id = server.uid()
        server.atomic_json(journal_dir / f"{later_id}.json", {
            "id": later_id, "created": server.now(), "status": "succeeded", "project_id": candidate_project["id"],
        })
    assert batch_job["id"] not in {task["id"] for task in server.tasks.list_all(limit=100, project_id=candidate_project["id"])}
    batch_file = server.store.root / "studio-candidates" / f"{batch_job['id']}.json"
    retained_snapshot = json.loads(batch_file.read_text(encoding="utf-8"))
    assert injected_old_row == [batch_file]
    assert None in retained_snapshot["before"]["shots"] and None in retained_snapshot["candidate"]["shots"]
    retained_snapshot["candidate"]["legacy_project_field"] = "较早的清单"
    for saved_shot in retained_snapshot["candidate"]["shots"]:
        if isinstance(saved_shot, dict):
            saved_shot["legacy_shot_field"] = "较早的镜头"
            saved_shot["image_history"].insert(0, None)
    retained_snapshot["candidate"]["shots"].append({"id": []})
    server.atomic_json(batch_file, retained_snapshot)
    with patch.object(server.tasks, "get", wraps=server.tasks.get) as task_lookup:
        items = client.get(candidate_route + "/unadopted-media").raise_for_status().json()["items"]
    looked_up = {call.args[0] for call in task_lookup.call_args_list}
    assert batch_job["id"] in looked_up and later_id not in looked_up
    assert len(items) == 3 and all(item["task_id"] == batch_job["id"] for item in items)
    another_project = create(client, {"title": "候选归属校验"})
    another_route = f"/api/projects/{another_project['id']}/unadopted-media"
    assert client.get(another_route).raise_for_status().json()["items"] == []
    assert client.post(another_route, json={**items[0], "updated": another_project["updated"]}).status_code == 404
    current = client.get(candidate_route).json()["project"]
    body = {"updated": current["updated"], "items": [items[0], {**items[1], "path": "missing.png"}]}
    assert client.post(candidate_route + "/unadopted-media", json=body).status_code == 404
    assert client.get(candidate_route).json()["project"]["updated"] == current["updated"]
    original_read_text = Path.read_text
    candidate_reads = []

    def read_with_candidate_count(path, *args, **kwargs):
        if path.parent.name == "studio-candidates":
            candidate_reads.append(path.stem)
        return original_read_text(path, *args, **kwargs)

    with patch.object(Path, "read_text", read_with_candidate_count):
        adopted = client.post(candidate_route + "/unadopted-media", json={**body, "items": items}).raise_for_status().json()
    assert candidate_reads == [items[0]["task_id"]], candidate_reads
    assert adopted["adopted"] == 3
    assert all(shot["image_history"] and shot["prompt"] == "后来改过的画面" for shot in adopted["project"]["shots"])
    assert client.get(candidate_route + "/unadopted-media").json()["items"] == []
    assert json.loads(batch_file.read_text(encoding="utf-8")) == retained_snapshot
    print("PASS: conflict candidates survive malformed journal rows and bulk adoption commits atomically")

    mode_project = create(client, {"working_text": "等待生图时会切换分镜方式。", "shots": [
        {"text": "等待生图时会切换分镜方式。", "image_prompt": "测试画面"}
    ]})
    mode_route = f"/api/projects/{mode_project['id']}"
    started.clear()
    release.clear()
    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "image", candidate_fixture):
        submitted = client.post(mode_route + "/shots/batch-images", json={})
        assert started.wait(5)
        client.put(mode_route, json={"split_mode": "paragraph"}).raise_for_status()
        release.set()
        outcome = result(client, submitted)["result"]
    assert outcome["generated"] == 0 and outcome["retained"] == [1]
    assert outcome["project"]["split_mode"] == "paragraph" and not outcome["project"]["shots"][0]["image"]
    assert len(client.get(mode_route + "/unadopted-media").raise_for_status().json()["items"]) == 1
    projects = client.get("/api/projects").raise_for_status().json()["projects"]
    listed = next(row for row in projects if row["id"] == mode_project["id"])
    rejected = result(client, client.post(mode_route + "/shots/prompts", json={}), "failed")
    assert rejected["error"].startswith("分镜方式或省图预算已变更")
    assert listed["export_blockers"][0] == rejected["error"]

    prompt_project = create(client, {"working_text": "等待提示词时也会切换分镜方式。", "shots": [
        {"text": "等待提示词时也会切换分镜方式。"}
    ]})
    prompt_route = f"/api/projects/{prompt_project['id']}"

    async def render_prompt_after_mode_change(_api, _cfg, _system, _request, project_id, _format):
        latest = server.store.load(project_id)
        latest.split_mode = "paragraph"
        server.store.save(latest)
        return json.dumps([{"id": 1, "desc_prompt": "生成的画面"}])

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(
        server, "structured_llm", side_effect=render_prompt_after_mode_change
    ) as renderer:
        rejected = result(client, client.post(prompt_route + "/shots/prompts", json={}), "failed")
    assert renderer.call_count == 1 and rejected["error"] == listed["export_blockers"][0]
    saved = client.get(prompt_route).raise_for_status().json()["project"]
    assert saved["split_mode"] == "paragraph" and not saved["shots"][0]["prompt"]
    print("PASS: a change in storyboard mode retains rendered images as candidates and blocks new generation")

    # Per-shot adapter and storage failures must not obscure successful writes from the same batch.
    mixed_images = create(client, {"working_text": manuscript, "shots": [
        {"text": value, "image_prompt": f"画面{i}"} for i, value in enumerate(text, 1)
    ]})
    mixed_route = f"/api/projects/{mixed_images['id']}"
    invalid_shot_id = mixed_images["shots"][0]["id"]
    release.set()

    async def mixed_image(_api, prompt, negative, ratio, resolution, directory, scope, **kwargs):
        info = await candidate_fixture(_api, prompt, negative, ratio, resolution, directory, scope, **kwargs)
        if scope.endswith("/" + invalid_shot_id):
            info.pop("input_hash")
        return info

    image_write_failures = []

    def fail_second_image_write(payload):
        if payload["id"] == mixed_images["id"]:
            second_shot = payload["shots"][1]
            if second_shot["image"] or second_shot["status"] == "生图失败":
                image_write_failures.append(payload["id"])
                raise sqlite3.OperationalError("fixture image project write failure")

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(
        server.API, "image", mixed_image
    ), fail_project_writes(fail_second_image_write):
        mixed_job = result(client, client.post(mixed_route + "/shots/batch-images", json={"concurrency": 2}))
    outcome = mixed_job["result"]
    assert len(image_write_failures) == 2 and outcome["generated"] == 1 and outcome["retained"] == []
    assert len(outcome["errors"]) == 2
    assert any("input_hash" in error for error in outcome["errors"])
    assert any("fixture image project write failure" in error and "未能保存失败状态" in error
               for error in outcome["errors"])
    first_failed, second_failed, saved = outcome["project"]["shots"]
    assert all(not row["image"] and not row["image_history"] for row in (first_failed, second_failed))
    assert first_failed["status"] == "生图失败"
    assert second_failed["status"] == mixed_images["shots"][1]["status"]
    assert saved["image"] and saved["image_history"] and not mixed_job.get("unadopted")
    print("PASS: image batches report per-shot render and write failures alongside committed images")

    # A failed candidate journal write must neither count as retention nor leak via another shot.
    partial = create(client, {"working_text": manuscript, "shots": [
        {"text": value, "image_prompt": f"画面{i}"} for i, value in enumerate(text, 1)
    ]})
    partial_route = f"/api/projects/{partial['id']}"
    started.clear()
    release.clear()
    write_json = server.bridge.atomic_json
    failure = []

    def fail_first_candidate_write(path, data):
        if path.parent.name == "studio-candidates" and not failure:
            failure.append(path)
            raise PermissionError("fixture candidate journal lock")
        write_json(path, data)

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "image", candidate_fixture):
        batch = client.post(partial_route + "/shots/batch-images", json={"concurrency": 2})
        assert started.wait(5)
        for shot in partial["shots"]:
            client.put(f"{partial_route}/shots/{shot['id']}", json={"image_prompt": "人工调整的画面"}).raise_for_status()
        with patch.object(server.bridge, "atomic_json", fail_first_candidate_write):
            release.set()
            job = result(client, batch)
    assert failure and job["unadopted"]
    outcome = job["result"]
    assert outcome["generated"] == 0 and len(outcome["retained"]) == 2, outcome
    assert len(outcome["errors"]) == 1 and "待采纳素材未登记" in outcome["errors"][0], outcome
    items = client.get(partial_route + "/unadopted-media").raise_for_status().json()["items"]
    assert {item["shot_id"] for item in items} == {partial["shots"][i - 1]["id"] for i in outcome["retained"]}
    assert all(not shot["image"] and shot["prompt"] == "人工调整的画面" for shot in outcome["project"]["shots"])
    print("PASS: a failed image candidate journal write reports an error and retains only durable entries")

    with sample_wav.open("rb") as audio:
        bgm = client.post(route + "/bgm", data={"updated": chosen["updated"]}, files={"file": ("existing.wav", audio, "audio/wav")})
    music = bgm.raise_for_status().json()["project"]
    assert music["bgm_mode"] == "custom" and client.get(server._media_url_for(music["bgm"])).status_code == 200
    muted = client.put(route, json={"bgm_mode": "none", "updated": music["updated"]}).raise_for_status().json()["project"]
    assert muted["bgm"] == music["bgm"]
    reused = client.put(route + "/bgm", json={"path": music["bgm"], "updated": muted["updated"]}).raise_for_status().json()["project"]
    assert reused["bgm_mode"] == "custom" and reused["bgm_options"][0]["path"] == music["bgm"]
    bgm_folder = Path(music["bgm"]).parent
    pending_bgm = bgm_folder / "incoming" / "unpublished.wav"
    shutil.copy2(sample_wav, pending_bgm)
    pending = client.put(route + "/bgm", json={"path": str(pending_bgm), "updated": reused["updated"]})
    assert pending.status_code == 400 and "本项目上传" in pending.json()["detail"]
    corrupt_bgm = bgm_folder / "unreadable.wav"
    corrupt_bgm.write_bytes(b"this is not audio")
    bad_choice = client.put(route + "/bgm", json={"path": str(corrupt_bgm), "updated": reused["updated"]})
    bad_upload = client.post(route + "/bgm", data={"updated": reused["updated"]}, files={
        "file": ("unreadable.wav", corrupt_bgm.read_bytes(), "audio/wav"),
    })
    assert bad_choice.status_code == bad_upload.status_code == 400
    assert bad_choice.json() == bad_upload.json() == {"detail": "背景音乐无法解码"}
    unchanged = client.get(route).raise_for_status().json()["project"]
    assert unchanged["updated"] == reused["updated"] and unchanged["bgm"] == reused["bgm"]
    print("PASS: actual BGM file upload, preview and disabling without losing selection")

    # Verify the actual provider adapter payload without generating or fetching an image.
    provider = client.post("/api/providers", json={
        "name": "Offline cover fixture", "kinds": ["image", "llm"], "model": "cover-mock",
        "base_url": "https://cover-fixture.example/v1", "enabled_models": ["cover-mock", "unclassified"],
        "model_capabilities": {"cover-mock": ["image", "image_text"], "unclassified": []},
    }).raise_for_status().json()["profile"]
    assert provider["declared_models"]["unclassified"] == []
    prepared = client.put(route, json={"image_model": provider["id"] + "::cover-mock"}).raise_for_status().json()["project"]
    cover_profile = server.get_profile_by_id(provider["id"])
    cover_without_text = {**cover_profile, "model_capabilities": {"cover-mock": ["image"], "unclassified": []}}
    preview_uri = route + "/cover/prompt-preview"
    with patch.object(server.bridge, "list_profiles", side_effect=[[cover_profile], [cover_without_text]]) as read:
        client.post(preview_uri, json={"main_title": "配置快照"}).raise_for_status()
        assert read.call_count == 1
    with patch.object(server.bridge, "list_profiles", return_value=[cover_without_text, cover_profile]) as read:
        blocked = client.post(preview_uri, json={"main_title": "能力已关闭"})
        assert blocked.status_code == 400 and "未声明带字封面能力" in blocked.json()["detail"]
        assert read.call_count == 1
    automatic = create(client, {"title": "默认封面模型"})
    auto_preview = f"/api/projects/{automatic['id']}/cover/prompt-preview"
    second_cover = {**cover_profile, "id": "second-cover"}
    with patch.object(server.bridge, "list_profiles", return_value=[cover_without_text, second_cover]) as read:
        blocked = client.post(auto_preview, json={})
        assert blocked.status_code == 400 and "未声明带字封面能力" in blocked.json()["detail"]
        assert read.call_count == 1
    print("PASS: cover model and text capability use one provider snapshot")
    cover_styles = client.get("/api/meta").raise_for_status().json()["cover_styles"]
    assert [(style["key"], style["name"]) for style in cover_styles] == [
        ("paper_ink", "撕纸书卷"), ("gold_3d", "立体金字"), ("epic_red", "史诗冲击"),
        ("portrait_pop", "人物纪实"), ("red_badge", "山河红签"), ("auto_style", "随项目画风"),
    ]
    for style in cover_styles:
        assert set(style) == {"key", "name", "description"}
        by_key = client.post(preview_uri, json={"style_key": style["key"]}).raise_for_status().json()
        by_name = client.post(preview_uri, json={"layout_style": " " + style["name"] + " "}).raise_for_status().json()
        assert by_key == by_name
        assert f'「{style["name"]}」：{style["description"]}' in by_key["prompt"]
    default_cover = client.post(preview_uri, json={}).raise_for_status().json()
    assert client.post(preview_uri, json={"style_key": "unknown-style"}).raise_for_status().json() == default_cover
    print("PASS: cover style metadata, legacy labels and default match the generated prompt")
    calls = []

    async def cover_transport(_api, method, endpoint, **kwargs):
        assert method == "POST" and endpoint == "images/generations"
        calls.append(kwargs["json"])
        return {"data": [{"b64_json": base64.b64encode(image_path.read_bytes()).decode("ascii")}]}

    async def suggest_fixture(_api, system, _copy, _scope):
        assert "我的手填主标题" in system and '"subtitle"' in system and '"title"' not in system
        return '{"title":"意外返回的标题","subtitle":"封面副标题","scene":"山间插画"}'

    with patch.object(Secrets, "get", classmethod(lambda *_: "offline-fixture")), patch.object(server.API, "llm", suggest_fixture):
        suggestion = result(client, client.post(route + "/cover/suggest", json={"main_title": "我的手填主标题"}))["result"]
        assert suggestion == {"subtitle": "封面副标题", "scene": "山间插画", "visual_prompt": "山间插画"}

    with patch.object(Secrets, "get", classmethod(lambda *_: "offline-fixture")), patch.object(server.API, "request", cover_transport):
        for title, layout, saved_layout in (
            ("测试主标题甲", {"style_key": "gold_3d"}, "立体金字"),
            ("测试主标题乙", {"layout_style": "史诗冲击"}, "史诗冲击"),
        ):
            cover_inputs = {"main_title": title, "subtitle": "封面副标题", "visual_prompt": "山间插画", "ratio": "9:16", **layout}
            preview = client.post(route + "/cover/prompt-preview", json=cover_inputs).raise_for_status().json()
            if not calls:
                changed = {**cover_inputs, "subtitle": "修改后", "preview_signature": preview["signature"]}
                assert "重新查看" in result(client, client.post(route + "/cover/generate", json=changed), "failed")["error"]
            response = result(client, client.post(route + "/cover/generate", json={**cover_inputs, "preview_signature": preview["signature"]}))
            saved_config = response["result"]["project"]["cover_config"]
            assert title == saved_config["main_title"].replace("\n", "")
            assert saved_config["layout_style"] == saved_layout
            assert preview["prompt"] == calls[-1]["prompt"] == response["result"]["prompt"]
    assert len(calls) == 2 and all("封面副标题" in call["prompt"] and "画面中不要出现任何可读文字" not in call["prompt"] for call in calls)
    state = client.get(route).raise_for_status().json()["project"]
    assert len(state["cover_history"]) >= 3
    previous_cover = state["cover_history"][-2]
    restored = client.put(route + "/cover/selection", json={"cover_id": previous_cover["id"], "updated": state["updated"]}).raise_for_status().json()["project"]
    assert restored["cover_image"] == previous_cover["path"] and len(restored["cover_history"]) == len(state["cover_history"])
    print("PASS: direct lettered cover adapter request, deduplicated histories and restoration (local fixture)")

    invoked.clear()
    release.clear()
    with patch.object(server.CoverImageAPI, "__init__", lambda *a, **k: None), patch.object(server.CoverImageAPI, "image", delayed_image):
        queued = client.post(route + "/cover/generate", json={"main_title": "封面并发候选", "ratio": "9:16"})
        assert invoked.wait(5)
        edit = client.put(route, json={"book_name": "等待封面时修改", "updated": restored["updated"]}).raise_for_status().json()["project"]
        cover_task_id = queued.json()["task_id"]
        write_json = server.bridge.atomic_json

        def fail_after_candidate_saved(path, record):
            if path.parent == journal_dir and path.stem == cover_task_id and record.get("unadopted"):
                raise OSError("fixture task journal failed after cover candidate was saved")
            write_json(path, record)

        with patch.object(server.bridge, "atomic_json", side_effect=fail_after_candidate_saved):
            release.set()
            job = result(client, queued, "failed")
        assert job["unadopted"]
    recovered = server.bridge.TaskManager(journal_dir)
    recovered.recover()
    recovered_task = recovered.get(cover_task_id)
    assert recovered_task["status"] == "interrupted" and not recovered_task.get("unadopted")
    candidate_file = server.store.root / "studio-candidates" / f"{job['id']}.json"
    journal_entry = json.loads(candidate_file.read_text(encoding="utf-8"))
    candidate_state = journal_entry["settings"]["studio_cover"]
    candidate_state["history"][:0] = [None, {"id": candidate_state["active"], "path": False}]
    server.atomic_json(candidate_file, journal_entry)
    candidate_reads.clear()
    with patch.object(server, "tasks", recovered):
        with patch.object(Path, "read_text", read_with_candidate_count):
            options = client.get(route + "/unadopted-media").raise_for_status().json()["items"]
        [cover_option] = [entry for entry in options if entry["kind"] == "cover"]
        assert candidate_reads.count(cover_option["task_id"]) == 1, candidate_reads
        adoption = {**cover_option, "updated": edit["updated"]}
        unrelated = {**journal_entry, "candidate": {**journal_entry["candidate"], "id": server.uid()}}
        server.atomic_json(candidate_file, unrelated)
        assert client.get(route + "/unadopted-media").raise_for_status().json()["items"] == []
        assert client.post(route + "/unadopted-media", json=adoption).status_code == 404
        server.atomic_json(candidate_file, journal_entry)
        latest = client.post(route + "/unadopted-media", json=adoption).raise_for_status().json()["project"]
    assert latest["cover_image"] == cover_option["path"] and latest["book_name"] == "等待封面时修改"
    print("PASS: concurrent cover result retained and explicitly adopted without replacing edits")

    # Concurrent writes start together, then each must extend the current override collection.
    for kind, collection, field in (("prompt", "prompts", "raw_text"), ("style", "styles", "prefix")):
        edits = {f"fixture-{kind}-left": "左边的版本", f"fixture-{kind}-right": "右边的版本"}
        with patch.object(server.store, "connect", side_effect=concurrent_write_connection), ThreadPoolExecutor(max_workers=2) as pool:
            replies = {
                pid: pool.submit(client.put, f"/api/prompts/{pid}", json={"kind": kind, field: text})
                for pid, text in edits.items()
            }
            for pid, reply in replies.items():
                assert reply.result(timeout=10).raise_for_status().json()[kind][field] == edits[pid]
        assert not gate.broken
        current = {item["id"]: item.get(field) for item in client.get("/api/prompts").raise_for_status().json()[collection]}
        for pid, text in edits.items():
            assert current.get(pid) == text
            [version] = client.get(f"/api/prompts/{pid}/versions", params={"kind": kind}).raise_for_status().json()["versions"]
            assert version["data"][field] == text
    print("PASS: concurrent prompt and style overrides keep current versions and histories")

    # The text being rendered and its provenance must survive a concurrent catalog refresh.
    prompt_path = "/api/prompts/fixture-snapshot"
    client.put(prompt_path, json={"raw_text": "第一版正文"}).raise_for_status()
    first_version = client.get(prompt_path + "/versions").raise_for_status().json()["versions"][0]["version"]
    rendered = threading.Event()
    resume = threading.Event()
    base_get = server.bridge.PromptLibrary.get

    def pause_after_render(library, pid, **variables):
        result = base_get(library, pid, **variables)
        if pid == "fixture-snapshot":
            rendered.set()
            assert resume.wait(5)
        return result

    def render_and_read_provenance():
        task = {"id": "fixture-task"}
        marker = server.bridge.active_task.set(task)
        try:
            return server.prompts.get("fixture-snapshot"), task["prompt_versions"]
        finally:
            server.bridge.active_task.reset(marker)

    with patch.object(server.bridge.PromptLibrary, "get", pause_after_render), ThreadPoolExecutor(max_workers=1) as pool:
        pending_read = pool.submit(render_and_read_provenance)
        try:
            assert rendered.wait(5)
            client.put(prompt_path, json={"raw_text": "第二版正文"}).raise_for_status()
            catalog = client.get("/api/prompts").raise_for_status().json()["prompts"]
            assert next(item for item in catalog if item["id"] == "fixture-snapshot")["raw_text"] == "第二版正文"
        finally:
            resume.set()
        actual_text, provenance = pending_read.result(timeout=5)
    assert actual_text == "第一版正文"
    assert provenance == [{"kind": "prompt", "id": "fixture-snapshot", "version": first_version}], provenance
    print("PASS: a concurrent catalog refresh cannot change the version of rendered prompt text")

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

    sentences = ["开场先讲清这个故事。"] + [f"第{i}段是为了验证镜数上限，内容完整保留。" for i in range(1, 7)]
    narration = "".join(sentences)
    limited = create(client, {"working_text": narration})
    limited_route = f"/api/projects/{limited['id']}"
    client.post(limited_route + "/copy/confirm", json={"updated": limited["updated"]}).raise_for_status()
    for route_suffix, key, value in (
        ("/split", "min_shots", "无法转换"),
        ("/shots/split", "max_shots", []),
    ):
        response = client.post(limited_route + route_suffix, json={key: value})
        assert response.status_code == 400 and key in response.json()["detail"]

    async def split_transport(_api, method, endpoint, **kwargs):
        assert method == "POST" and endpoint == "chat/completions"
        request = json.loads(kwargs["json"]["messages"][1]["content"])
        assert request["original_text"] == narration
        body = json.dumps([item["id"] for item in request["boundaries"]])
        return {"choices": [{"message": {"content": body}, "finish_reason": "stop"}]}

    limits = {"min_shots": "2", "max_shots": 2}
    with patch.object(Secrets, "get", classmethod(lambda *_: "offline-fixture")), patch.object(
        server.API, "request", autospec=True, side_effect=split_transport
    ) as model_request:
        generated = result(client, client.post(limited_route + "/split", json=limits))
        replayed = result(client, client.post(limited_route + "/shots/split", json=limits))
    assert model_request.call_count == 1 and replayed["cache_hits"][0]["kind"] == "storyboard"
    first_shots = generated["result"]["project"]["shots"]
    cached_shots = replayed["result"]["split_candidate"]["shots"]
    assert len(first_shots) == len(cached_shots) == 2
    assert [shot["text"] for shot in first_shots] == [shot["text"] for shot in cached_shots]
    assert [shot["source_range"] for shot in first_shots] == [shot["source_range"] for shot in cached_shots]
    assert first_shots[0]["text"] == sentences[0] and "".join(shot["text"] for shot in first_shots) == narration
    print("PASS: original and cached split results use the same validated shot limits and preserve the text")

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
        result(client, client.post(uncertain_route + "/batch-images"), status="failed")
        stopped = result(client, client.post(uncertain_route + "/prompts"), status="failed")
        assert "提交结果不确定" in stopped["error"]
    assert uncertain_calls == ["chat/completions"]
    print("PASS: prompt batches checkpoint, both entry points resume, and an already recorded LLM response avoids a repeat request")

print(f"Workflow regressions passed. Data: {root}")
