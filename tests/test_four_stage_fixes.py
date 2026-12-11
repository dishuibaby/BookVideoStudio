import asyncio
import json
import os
import sys
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import patch

workspace = Path(__file__).resolve().parent.parent
root = Path(tempfile.mkdtemp(prefix="four-stage-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402
from app.core import Shot  # noqa: E402
from app.dynamics import ANIMATIONS, DEFAULT_ANIMATIONS, KEYFRAME_MOTIONS, normalize_dynamics  # noqa: E402
from app.providers import ContentReviewRejected, SpeechContentReviewRejected  # noqa: E402
from studio_cover import prepend_cover_frame  # noqa: E402


def wait_task(client: TestClient, task_id: str) -> dict:
    for _ in range(80):
        row = client.get(f"/api/tasks/{task_id}").raise_for_status().json()["task"]
        if row["status"] in ("succeeded", "failed", "cancelled"):
            return row
        time.sleep(0.03)
    raise TimeoutError(f"Task {task_id} timed out")


def make_wav(path: Path, seconds: float = 1.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00\x00" * int(16000 * seconds))


def make_png(path: Path, size=(540, 960), color=(20, 40, 80)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def run_tests() -> None:
    client = TestClient(server.app, base_url="http://127.0.0.1")
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

    # Seed one LLM + Image + TTS profile so profile lookups succeed offline
    with server.store.connect() as c:
        c.execute("DELETE FROM projects")
    server.store.set_setting(
        "profiles",
        [
            {
                "id": "p-llm",
                "name": "Test LLM",
                "provider": "openai",
                "base_url": "https://example.com/v1",
                "kind": "llm",
                "kinds": ["llm"],
                "model": "gpt-4o-mini",
                "secret_ref": "test-llm-ref",
                "enabled_models": ["gpt-4o-mini"],
            },
            {
                "id": "p-img",
                "name": "Test IMG",
                "provider": "openai",
                "base_url": "https://example.com/v1",
                "kind": "image",
                "kinds": ["image"],
                "model": "img-model",
                "secret_ref": "test-img-ref",
                "enabled_models": ["img-model"],
                "model_capabilities": {"img-model": ["image", "image_scene", "image_text"]},
            },
            {
                "id": "p-tts",
                "name": "Test TTS",
                "provider": "openai",
                "base_url": "https://example.com/v1",
                "kind": "tts",
                "kinds": ["tts"],
                "model": "tts-model",
                "secret_ref": "test-tts-ref",
                "enabled_models": ["tts-model"],
            },
        ],
    )
    server.store.set_setting("active_llm", "p-llm")
    server.store.set_setting("active_image", "p-img")
    server.store.set_setting("active_tts", "p-tts")

    # ─── Stage 1: Copywriting (3-round retry, length fallback, numeric guard, preflight) ───
    p1 = client.post("/api/projects", json={
        "title": "文案测试",
        "original_text": "1998年他写下第一本书，一共300页，卖了50万册。",
        "working_text": "1998年他写下第一本书，一共300页，卖了50万册。",
    }).raise_for_status().json()["project"]
    pid = p1["id"]

    calls = []

    async def rewrite_retry_fixture(_api, system, user, _scope):
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            return "太短了。"
        return "1999年他写下第一本书，一共300页，卖了50万册，让人感动。"

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", rewrite_retry_fixture):
        res = client.post(f"/api/projects/{pid}/copy/rewrite").raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        cand = task["result"]["copy_candidate"]
        assert cand["rounds_tried"] == 2
        assert cand["numeric_changed"] is True
        assert cand["requires_ack"] is True
        assert cand["length_warning"] is False

    # 3 rounds all over length -> should return best candidate with length_warning instead of failing
    async def rewrite_all_long_fixture(_api, system, user, _scope):
        return "这是故意写得很长很长很长很长很长很长很长很长很长很长很长很长很长很长的一段测试文案。"

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", rewrite_all_long_fixture):
        res = client.post(f"/api/projects/{pid}/copy/rewrite").raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        cand = task["result"]["copy_candidate"]
        assert cand["rounds_tried"] == 3
        assert cand["length_warning"] is True
        assert cand["requires_ack"] is True
        assert any("超出 ±20%" in f for f in cand["flags"])

    # Preflight numeric guard: changing 1998->1989 must revert to original
    async def preflight_numeric_fixture(_api, system, user, _scope):
        return json.dumps({
            "risk_level": "low",
            "summary": "测试数字变动",
            "changes": [],
            "visual_notes": [],
            "revised_text": "1989年他写下第一本书，一共300页，卖了50万册。",
        })

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", preflight_numeric_fixture):
        res = client.post(f"/api/projects/{pid}/copy/preflight").raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        cand = task["result"]["copy_candidate"]
        assert cand["after"] == cand["before"]
        assert cand["preflight_report"].get("guarded_original") is True
    print("PASS: Stage 1 copywriting 3-round retry, length fallback, numeric guard & preflight")

    # ─── Stage 2: Storyboard clamp protects opening shot, dynamic max_shots, long_shot_warnings, safety retries ───
    sample_shots = [Shot(text=f"第{i}句测试内容很长。", source_range=[i * 10, (i + 1) * 10]) for i in range(6)]
    sample_shots[0] = Shot(text="首句独立。", source_range=[0, 5])
    clamped = server._clamp_shots_to_range(sample_shots, 3)
    assert len(clamped) == 3
    assert clamped[0].text == "首句独立。"

    # With no global count override, automatic mode uses the compact range for this text.
    long_sentences = [f"这是第{i:02d}句用于测试长文本智能分镜的完整句子，包含足够多的汉字以触发多镜拆分。" for i in range(1, 35)]
    long_text = "".join(long_sentences)
    p2 = client.post("/api/projects", json={
        "title": "分镜测试",
        "original_text": long_text,
        "working_text": long_text,
    }).raise_for_status().json()["project"]
    p2_id = p2["id"]
    client.post(f"/api/projects/{p2_id}/copy/confirm", json={"updated": p2["updated"]}).raise_for_status()

    async def split_long_fixture(_api, system, user, _scope):
        payload = json.loads(user)
        ids = [b["id"] for b in payload["boundaries"]]
        return json.dumps(ids)

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", split_long_fixture):
        res = client.post(f"/api/projects/{p2_id}/shots/split", json={"mode": "ai"}).raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        compact_policy = server.storyboard_policy_for_text(long_text, compact=True)
        assert task["result"]["shot_count"] <= compact_policy.max_shots or task["result"].get("warning")

    defaults = client.put("/api/settings", json={"storyboard_min_shots": 2, "storyboard_max_shots": 4}).raise_for_status().json()
    assert (defaults["storyboard_min_shots"], defaults["storyboard_max_shots"]) == (2, 4)
    assert client.put("/api/settings", json={"storyboard_min_shots": 5}).status_code == 400

    async def split_with_defaults(_api, system, user, _scope):
        assert "2～4 镜" in system and "不超过 4 镜" in system
        return await split_long_fixture(_api, system, user, _scope)

    with patch.object(server.API, "__init__", lambda *a, **k: None), patch.object(server.API, "llm", split_with_defaults):
        res = client.post(f"/api/projects/{p2_id}/shots/split", json={"mode": "ai", "regenerate": True}).raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        assert task["result"]["shot_count"] <= 4 or "无法在保留首句规则和单镜上限时合并" in task["result"]["warning"]
    client.put("/api/settings", json={"storyboard_min_shots": "", "storyboard_max_shots": ""}).raise_for_status()

    # long_shot_warnings in project payload + Image & TTS safety fallback
    p3 = client.post("/api/projects", json={
        "title": "审核兜底测试",
        "working_text": "这是一句超过八十个字的超长测试旁白用来触发长镜头警告并且包含医院和枪支描述以便验证合规兜底逻辑是否能够自动完成重绘和配音。" * 2,
        "shots": [
            {"text": "这是一句超过八十个字的超长测试旁白用来触发长镜头警告并且包含医院和枪支描述以便验证合规兜底逻辑是否能够自动完成重绘和配音。" * 2,
             "prompt": "医院里的急救画面，带有枪支和血腥细节"}
        ],
    }).raise_for_status().json()["project"]
    assert len(p3["long_shot_warnings"]) == 1
    assert p3["long_shot_warnings"][0]["over_char_limit"] is True

    p3_id = p3["id"]
    img_calls = []

    async def mock_image(_api, prompt, neg, ratio, res_str, directory, scope, reference="", resume=None, force=False):
        img_calls.append(prompt)
        if len(img_calls) == 1:
            raise ContentReviewRejected("content_review_rejected")
        out = Path(directory) / "safe.png"
        make_png(out)
        return {"path": str(out), "input_hash": "h-safe"}

    async def mock_llm_safety(_api, system, user, _scope):
        return "温馨的医疗护理室内场景，明亮柔和光线"

    with patch.object(server.API, "__init__", lambda *a, **k: None), \
         patch.object(server.API, "image", mock_image), \
         patch.object(server.API, "llm", mock_llm_safety):
        res = client.post(f"/api/projects/{p3_id}/shots/batch-images", json={"concurrency": 1}).raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        assert len(img_calls) == 2

    tts_calls = []

    async def mock_tts(_api, text, voice, speed, directory, scope, force=False):
        tts_calls.append(text)
        if len(tts_calls) == 1:
            raise SpeechContentReviewRejected("tts_rejected")
        out = Path(directory) / "safe.wav"
        make_wav(out, 1.5)
        return {"path": str(out), "duration_us": 1_500_000, "input_hash": "a-safe", "subtitles": []}

    async def mock_llm_tts_safety(_api, system, user, _scope):
        return "这是一句中性安全的测试旁白。"

    with patch.object(server.API, "__init__", lambda *a, **k: None), \
         patch.object(server.API, "synthesize", mock_tts), \
         patch.object(server.API, "llm", mock_llm_tts_safety):
        res = client.post(f"/api/projects/{p3_id}/audio/batch").raise_for_status().json()
        task = wait_task(client, res["task_id"])
        assert task["status"] == "succeeded", task
        assert len(tts_calls) == 2
    print("PASS: Stage 2 storyboard clamp, dynamic max_shots, long_shot_warnings, image/TTS safety fallback")

    # ─── Stage 3: Cover ratio matches project ratio & prepend_cover_frame shifts 0s titles ───
    proj_cover = server.store.load(p3_id)
    proj_cover.ratio = "9:16"
    cfg, _, _, _ = server._cover_generation_options(proj_cover, {"main_title": "测试书名"})
    assert cfg["ratio"] == "9:16"

    draft_dir = root / "drafts" / "sample_draft"
    (draft_dir / "materials").mkdir(parents=True, exist_ok=True)
    img_m = draft_dir / "materials" / "shot1.png"
    aud_m = draft_dir / "materials" / "shot1.wav"
    make_png(img_m)
    make_wav(aud_m, 2.0)
    (draft_dir / "draft_content.json").write_text(json.dumps({
        "duration": 2_000_000,
        "materials": {
            "videos": [{"id": "v1", "path": str(img_m)}],
            "audios": [{"id": "a1", "path": str(aud_m)}],
            "texts": [{"id": "t1", "content": "标题"}],
        },
        "tracks": [
            {"type": "video", "name": "画面", "segments": [
                {"material_id": "v1", "target_timerange": {"start": 0, "duration": 2_000_000},
                 "source_timerange": {"start": 0, "duration": 2_000_000}}
            ]},
            {"type": "audio", "name": "配音", "segments": [
                {"material_id": "a1", "target_timerange": {"start": 0, "duration": 2_000_000}, "volume": 1.0}
            ]},
            {"type": "text", "name": "顶部钩子标题", "segments": [
                {"material_id": "t1", "target_timerange": {"start": 0, "duration": 2_000_000}}
            ]},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    (draft_dir / "hu-buddy-manifest.json").write_text(json.dumps({"materials": []}), encoding="utf-8")
    cover_src = root / "cover.png"
    make_png(cover_src)
    frame_us = prepend_cover_frame(draft_dir, cover_src, proj_cover)
    updated_content = json.loads((draft_dir / "draft_content.json").read_text(encoding="utf-8"))
    hook_seg = next(t for t in updated_content["tracks"] if t["name"] == "顶部钩子标题")["segments"][0]
    assert hook_seg["target_timerange"]["start"] == frame_us
    assert hook_seg["target_timerange"]["start"] + hook_seg["target_timerange"]["duration"] == 2_000_000
    print("PASS: Stage 3 cover ratio matches project & prepend_cover_frame shifts titles past frame 1")

    # Role defaults, an adopted second rewrite, and a stored cover draft.
    settings = {
        f"{role}_llm_{key}": value
        for role in server.LLM_ROLES
        for key, value in (("provider_id", "p-llm"), ("model", f"model-{role}"))
    }
    profiles = server.store.setting("profiles")
    profiles[0]["enabled_models"] += [f"model-{role}" for role in server.LLM_ROLES]
    server.store.set_setting("profiles", profiles)
    client.put("/api/settings", json={**settings, "image_concurrency": 2, "tts_concurrency": 3}).raise_for_status()
    assert all(client.get("/api/settings").json()[key] == value for key, value in settings.items())
    assert client.put("/api/settings", json={"tts_concurrency": 0}).status_code == 400
    assert client.post(f"/api/projects/{pid}/shots/split", json={"min_shots": 4, "max_shots": 2}).status_code == 400
    assert all(server._get_project_llm_profile(role=role)["model"] == f"model-{role}" for role in server.LLM_ROLES)
    assert server._subtitle_llm_profile()["model"] == "model-calibration"
    copy_path = f"/api/projects/{pid}"
    working = "这是已经采纳的第一轮书稿，这一轮需要再改写。"
    revised = "这是第二轮改写后的书稿，可以继续确认并采纳。"
    client.put(copy_path, json={"working_text": working}).raise_for_status()

    async def rewrite_current(api, _system, user, _scope):
        assert api.fixture_model == "model-recreation_review" and user == working
        return revised

    def record_model(api, _store, config, _token, _progress):
        api.fixture_model = config["model"]

    with patch.object(server.API, "__init__", record_model), patch.object(server.API, "llm", rewrite_current):
        response = client.post(copy_path + "/copy/rewrite", json={"source_mode": "working"}).raise_for_status()
        result = wait_task(client, response.json()["task_id"])
    candidate = result["result"]["copy_candidate"]
    assert candidate["before"] == working and candidate["source_label"] == "当前工作稿"
    applied = client.post(copy_path + "/copy/apply", json={"task_id": result["id"]}).raise_for_status()
    assert applied.json()["project"]["working_text"] == revised
    cover_inputs = {"main_title": "第一行\n第二行", "subtitle": "副标题", "episode_tag": "上集",
                    "ratio": "3:4", "resolution": "1K", "layout_style": "人物纪实", "visual_prompt": "书桌"}
    client.put(copy_path + "/cover/draft", json=cover_inputs).raise_for_status()
    first_draft = client.get(copy_path).json()["project"]["cover_draft"]
    assert {key: first_draft[key] for key in cover_inputs} == cover_inputs

    other_project = client.post("/api/projects", json={
        "title": "另一项目", "ratio": "16:9", "resolution": "2K",
    }).raise_for_status().json()["project"]
    other_path = f"/api/projects/{other_project['id']}"
    fresh_other = client.get(other_path).raise_for_status().json()["project"]
    assert fresh_other["cover_draft"] == {} and fresh_other["cover_history"] == []
    other_cover = {
        "main_title": "另一项目的封面", "subtitle": "", "episode_tag": "", "visual_prompt": "",
        "ratio": "16:9", "resolution": "2K", "layout_style": "黑白纪实·金字",
        "title_layout": {"direction": "vertical", "position": "top-right"},
    }
    client.put(other_path + "/cover/draft", json=other_cover).raise_for_status()
    other_draft = client.get(other_path).json()["project"]["cover_draft"]
    assert {key: other_draft[key] for key in other_cover} == other_cover
    assert client.get(copy_path).json()["project"]["cover_draft"] == first_draft
    print("PASS: cover defaults, layouts and empty history are isolated by project")

    # Block every worker kind until its configured cap is reached and both are active.
    captions = [f"第{i}镜的图书旁白。" for i in range(1, 5)]
    route = "/api/projects/" + client.post("/api/projects", json={
        "title": "并发回归", "working_text": "".join(captions),
        "shots": [{"text": caption, "prompt": f"书架与书桌{i}"} for i, caption in enumerate(captions)],
    }).raise_for_status().json()["project"]["id"]
    limits = {"image": 2, "tts": 3}
    active = dict.fromkeys(limits, 0)
    peaks = dict.fromkeys(limits, 0)
    overlap = False

    async def generation_delay(kind):
        nonlocal overlap
        active[kind] += 1
        peaks[kind] = max(peaks[kind], active[kind])
        overlap |= all(active.values())
        try:
            await asyncio.sleep(.12)
        finally:
            active[kind] -= 1

    async def image_fixture(_api, prompt, _negative, _ratio, _res, directory, scope, **_):
        await generation_delay("image")
        path = Path(directory) / f"{scope.split('/')[-1]}.png"
        make_png(path)
        return {"path": str(path), "input_hash": prompt}

    async def tts_fixture(_api, text, _voice, _speed, directory, scope, **_):
        await generation_delay("tts")
        path = Path(directory) / f"{scope.split('/')[-1]}.wav"
        make_wav(path)
        return {"path": str(path), "input_hash": text, "duration_us": 1_000_000}

    # A TestClient context runs overlapping requests in one application event loop.
    with TestClient(server.app, base_url="http://127.0.0.1") as parallel_client, \
         patch.object(server.API, "__init__", lambda *args, **kwargs: None), \
         patch.object(server.API, "image", image_fixture), patch.object(server.API, "synthesize", tts_fixture):
        parallel_client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        image_job = parallel_client.post(route + "/shots/batch-images").raise_for_status().json()
        tts_job = parallel_client.post(route + "/audio/batch").raise_for_status().json()
        assert all(wait_task(parallel_client, item["task_id"])["result"]["generated"] == 4 for item in (image_job, tts_job))
        final = parallel_client.get(route).raise_for_status().json()["project"]
    assert overlap and peaks == limits, peaks
    assert all(shot["image"] and shot["audio"] and shot["subtitles"] and shot["image_history"]
               for shot in final["shots"])
    print("PASS: separate model defaults, second rewrite, saved cover draft and simultaneous image/TTS caps")

    # ─── Stage 4: Dynamics animation legacy compatibility, full valid set, narration_volume ───
    for old_name, expected_motion in [("放大", "zoom_in"), ("缩小", "zoom_out"), ("左移", "pan_left"), ("右移", "pan_right"), ("上移", "kenburns_up"), ("下移", "kenburns_down")]:
        sanitized = server._sanitize_dynamics_template({"animation": [old_name], "motion": [], "strength": 1.2})
        assert sanitized["animation"] == [] and sanitized["motion"] == [expected_motion]
        assert normalize_dynamics(sanitized)["motion"] == [expected_motion]

    assert DEFAULT_ANIMATIONS.keys() <= ANIMATIONS.keys()
    meta = client.get("/api/meta").raise_for_status().json()
    assert {item["value"] for item in meta["dynamics_animations"]} == DEFAULT_ANIMATIONS.keys()
    assert {item["value"] for item in meta["dynamics_motions"]} == KEYFRAME_MOTIONS.keys()

    upd = client.put(f"/api/projects/{p3_id}", json={
        "dynamics_template": {"animation": ["左移"], "motion": [], "strength": 1.4},
        "narration_volume": 8.5,
    }).raise_for_status().json()["project"]
    assert upd["dynamics_template"]["motion"] == ["pan_left"]
    assert upd["dynamics_template"]["strength"] == 1.4
    assert upd["narration_volume"] == 8.5
    print("PASS: Stage 4 dynamics migration, meta lists & narration_volume update")


if __name__ == "__main__":
    run_tests()
