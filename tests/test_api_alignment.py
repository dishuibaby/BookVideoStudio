import json
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

workspace = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(workspace / "backend"))
if "server" not in sys.modules:
    os.environ["BINGVBOX_STUDIO_DATA_DIR"] = tempfile.mkdtemp(prefix="api-test-", dir=workspace / "tmp")

import server
from app.core import Secrets
import httpx
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient


def check_registered_routes(routes):
    expected = set(Path(__file__).with_name("studio_api_routes.txt").read_text(encoding="utf-8").splitlines())
    registered = Counter(
        f"{method} {route.path}"
        for route in routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/")
        for method in route.methods
    )
    missing = sorted(expected - registered.keys())
    duplicates = sorted(route for route, count in registered.items() if count > 1)
    assert not missing, f"Missing registered API routes: {missing}"
    assert not duplicates, f"Duplicate registered API routes: {duplicates}"
    print(f"PASS: all {len(expected)} baseline API routes registered without duplicates")


check_registered_routes(server.app.routes)


def no_external(*args, **kwargs):
    raise OSError("接口测试禁用网络与凭证写入")


async def no_external_async(*args, **kwargs):
    no_external()


Secrets.get = classmethod(lambda cls, *args: "")
Secrets.set = classmethod(no_external)
httpx.HTTPTransport.handle_request = no_external
httpx.AsyncHTTPTransport.handle_async_request = no_external_async
client = TestClient(server.app, base_url="http://127.0.0.1")
client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

results = []
failures = []


def check(name: str, resp, allowed_statuses: set[int], extra_fn=None):
    ok = resp.status_code in allowed_statuses
    msg = f"{name}: HTTP {resp.status_code}"
    if ok and extra_fn:
        try:
            extra_ok, detail = extra_fn(resp)
            if not extra_ok:
                ok = False
                msg += f" | ASSERT FAILED: {detail}"
        except Exception as e:
            ok = False
            msg += f" | EXCEPTION: {e}"
    if not ok:
        msg += f" | body={resp.text[:200]}"
        failures.append(msg)
    results.append(("PASS" if ok else "FAIL", msg))


# 1. Basic & Meta & SPA safety
check("GET /api/health", client.get("/api/health"), {200})
check("GET /api/meta", client.get("/api/meta"), {200})
check("GET /api/settings", client.get("/api/settings"), {200})
check("GET /api/prompts", client.get("/api/prompts"), {200})
check("GET /api/tasks", client.get("/api/tasks"), {200})
check("GET /api/records", client.get("/api/records"), {200})
check("GET /api/providers", client.get("/api/providers"), {200})
check("GET /api/comment-guide/templates", client.get("/api/comment-guide/templates"), {200})
check(
    "GET /api/nonexistent-endpoint -> 404 JSON (not HTML)",
    client.get("/api/nonexistent-endpoint"),
    {404},
    lambda r: ("application/json" in r.headers.get("content-type", ""), r.headers.get("content-type")),
)
check("GET / -> SPA index.html", client.get("/"), {200})

# 2. Provider CRUD + fetch-models
r_prov = client.post(
    "/api/providers",
    json={
        "name": "__test_prov__",
        "base_url": "http://127.0.0.1:9999/v1",
        "api_key": "",
        "kinds": ["llm"],
        "available_models": ["m1"],
        "enabled_models": ["m1"],
    },
)
check("POST /api/providers", r_prov, {200})
prov_id = r_prov.json().get("profile", {}).get("id", "")
if prov_id:
    check("PUT /api/providers/{pid}", client.put(f"/api/providers/{prov_id}", json={"name": "__test_prov_2__"}), {200})
    # fetch-models against closed port should return 400 (network error), NOT 404/405/422
    check("POST /api/providers/fetch-models", client.post("/api/providers/fetch-models", json={"base_url": ""}), {400})
    check(
        "POST /api/providers/{pid}/fetch-models",
        client.post(f"/api/providers/{prov_id}/fetch-models", json={"base_url": ""}),
        {400},
    )
    check("DELETE /api/providers/{pid}", client.delete(f"/api/providers/{prov_id}"), {200})

# 3. Comment Guide Templates CRUD + Render
r_tpl = client.post(
    "/api/comment-guide/templates",
    json={"name": "__test_tpl__", "content": "点击下方链接看《{book_name}》{title}"},
)
check("POST /api/comment-guide/templates", r_tpl, {200})
tpl_id = r_tpl.json().get("template", {}).get("id", "")
if tpl_id:
    check(
        "PUT /api/comment-guide/templates/{tid}",
        client.put(f"/api/comment-guide/templates/{tpl_id}", json={"name": "__test_tpl_2__", "content": "看《{book_name}》"}),
        {200},
    )
    check(
        "POST /api/comment-guide/render (with template_id)",
        client.post("/api/comment-guide/render", json={"template_id": tpl_id, "book_name": "测试书"}),
        {200},
        lambda r: ("测试书" in r.json().get("text", ""), r.text),
    )
    check(
        "POST /api/comment-guide/render (template_text fallback)",
        client.post("/api/comment-guide/render", json={"template_id": "nonexistent", "template_text": "书名:{book_name}", "book_name": "红楼梦"}),
        {200},
        lambda r: ("红楼梦" in r.json().get("text", ""), r.text),
    )
    check("DELETE /api/comment-guide/templates/{tid}", client.delete(f"/api/comment-guide/templates/{tpl_id}"), {200})

# 4. Project CRUD + bi-directional field aliases + shot routes
r_proj = client.post(
    "/api/projects",
    json={
        "name": "__test_align_proj__",
        "book_name": "测试书名",
        "video_url": "https://example.com/v/1",
        "source_text": "原文内容第一句。原文内容第二句。",
        "draft_text": "二创文案第一句。二创文案第二句。",
        "orientation": "landscape",
        "aspect_ratio": "16:9",
        "show_person_name": True,
        "show_disclaimer": True,
        "art_style": "default",
        "speech_rate": 1.15,
        "shots": [
            {"narration": "镜头一旁白", "image_prompt": "镜头一提示词"},
            {"narration": "镜头二旁白", "image_prompt": "镜头二提示词"},
        ],
    },
)
check(
    "POST /api/projects (with aliases)",
    r_proj,
    {200},
    lambda r: (
        r.json()["project"]["title"] == "__test_align_proj__"
        and r.json()["project"]["name"] == "__test_align_proj__"
        and r.json()["project"]["source_url"] == "https://example.com/v/1"
        and r.json()["project"]["video_url"] == "https://example.com/v/1"
        and r.json()["project"]["original_text"] == "原文内容第一句。原文内容第二句。"
        and r.json()["project"]["working_text"] == "二创文案第一句。二创文案第二句。"
        and r.json()["project"]["width"] == 1920
        and r.json()["project"]["height"] == 1080
        and r.json()["project"]["orientation"] == "landscape"
        and r.json()["project"]["ratio"] == "16:9"
        and r.json()["project"]["person_name_enabled"] is True
        and r.json()["project"]["disclaimer_enabled"] is True
        and len(r.json()["project"]["shots"]) == 2
        and r.json()["project"]["shots"][0]["text"] == "镜头一旁白"
        and r.json()["project"]["shots"][0]["narration"] == "镜头一旁白"
        and r.json()["project"]["shots"][0]["prompt"] == "镜头一提示词"
        and r.json()["project"]["shots"][0]["image_prompt"] == "镜头一提示词",
        f"Alias mismatch: {json.dumps(r.json()['project'], ensure_ascii=False)[:300]}",
    ),
)

proj = r_proj.json().get("project", {})
pid = proj.get("id", "")
shot0_id = proj["shots"][0]["id"] if proj.get("shots") else "0"

if pid:
    check("GET /api/projects", client.get("/api/projects"), {200})
    check("GET /api/projects/{pid}", client.get(f"/api/projects/{pid}"), {200})

    # Update via alias while old canonical field is still in payload (simulating StudioPage)
    edited_proj = dict(proj)
    edited_proj["name"] = "__test_align_proj_renamed__"
    edited_proj["draft_text"] = "更新后的二创文案。"
    edited_proj["orientation"] = "portrait"
    r_upd = client.put(f"/api/projects/{pid}", json=edited_proj)
    check(
        "PUT /api/projects/{pid} (alias edit wins when canon unchanged)",
        r_upd,
        {200},
        lambda r: (
            r.json()["project"]["title"] == "__test_align_proj_renamed__"
            and r.json()["project"]["working_text"] == "更新后的二创文案。"
            and r.json()["project"]["orientation"] == "portrait"
            and r.json()["project"]["width"] == 1080
            and r.json()["project"]["height"] == 1920,
            f"Got title={r.json()['project']['title']} w={r.json()['project']['width']}",
        ),
    )

    # Shot CRUD & aliases (using shot.id AND integer index)
    check(
        "PUT /api/projects/{pid}/shots/{shot_id}",
        client.put(f"/api/projects/{pid}/shots/{shot0_id}", json={"narration": "修改后旁白", "image_prompt": "修改后提示词"}),
        {200},
        lambda r: (r.json()["project"]["shots"][0]["text"] == "修改后旁白", r.text[:200]),
    )
    check(
        "PUT /api/projects/{pid}/shots/0 (by index)",
        client.put(f"/api/projects/{pid}/shots/0", json={"narration": "按序号修改旁白"}),
        {200},
        lambda r: (r.json()["project"]["shots"][0]["text"] == "按序号修改旁白", r.text[:200]),
    )

    # Workflow task-submitting endpoints (check 200 + task_id, and check GET /api/tasks/{tid} has both progress & percent)
    current = client.get(f"/api/projects/{pid}").raise_for_status().json()["project"]
    client.post(f"/api/projects/{pid}/copy/confirm", json={"updated": current["updated"]}).raise_for_status()
    r_split = client.post(f"/api/projects/{pid}/shots/split", json={"mode": "paragraph", "min_shots": 1, "max_shots": 5})
    check("POST /api/projects/{pid}/shots/split", r_split, {200})
    tid = r_split.json().get("task_id", "")
    if tid:
        r_task = client.get(f"/api/tasks/{tid}")
        check(
            "GET /api/tasks/{tid} (has progress & percent & status)",
            r_task,
            {200},
            lambda r: ("progress" in r.json() and "percent" in r.json() and "status" in r.json(), r.text[:200]),
        )
        check("POST /api/tasks/{tid}/cancel", client.post(f"/api/tasks/{tid}/cancel"), {200})

    # Re-fetch shot id after split
    proj_after = client.get(f"/api/projects/{pid}").json()["project"]
    shot0_id = proj_after["shots"][0]["id"] if proj_after.get("shots") else "0"

    # Check all other project aliased routes exist (not 404/405/422)
    check("POST /api/projects/{pid}/intake (video_url)", client.post(f"/api/projects/{pid}/intake", json={"video_url": "https://example.com/v/2"}), {200})
    check("POST /api/projects/{pid}/copy/check", client.post(f"/api/projects/{pid}/copy/check", json={}), {200})
    check("POST /api/projects/{pid}/copy/rewrite", client.post(f"/api/projects/{pid}/copy/rewrite", json={}), {200})
    check("POST /api/projects/{pid}/shots/prompts", client.post(f"/api/projects/{pid}/shots/prompts", json={}), {200})
    check("POST /api/projects/{pid}/shots/first-image", client.post(f"/api/projects/{pid}/shots/first-image", json={}), {200})
    check("POST /api/projects/{pid}/shots/batch-images", client.post(f"/api/projects/{pid}/shots/batch-images", json={"concurrency": 2}), {200})
    check("POST /api/projects/{pid}/shots/{shot_id}/prompt", client.post(f"/api/projects/{pid}/shots/{shot0_id}/prompt", json={"narration": "测试"}), {200})
    check("POST /api/projects/{pid}/shots/{shot_id}/image", client.post(f"/api/projects/{pid}/shots/{shot0_id}/image", json={"image_prompt": "测试"}), {200})
    check("POST /api/projects/{pid}/shots/{shot_id}/audio", client.post(f"/api/projects/{pid}/shots/{shot0_id}/audio", json={}), {200})
    check("POST /api/projects/{pid}/shots/{shot_id}/select-image (missing file -> 404 detail)", client.post(f"/api/projects/{pid}/shots/{shot0_id}/select-image", json={"image_path": "C:/nonexistent.png"}), {404})
    check("POST /api/projects/{pid}/audio/batch", client.post(f"/api/projects/{pid}/audio/batch", json={}), {200})
    check(
        "POST /api/projects/{pid}/audio/align-upload",
        client.post(
            f"/api/projects/{pid}/audio/align-upload",
            files={"file": ("test.mp3", b"fake-audio-bytes", "audio/mpeg")},
            data={"calibrate_mode": "local", "max_chars": "12"},
        ),
        {200},
    )
    check(
        "POST /api/projects/{pid}/audio/apply-alignment (missing file -> 400)",
        client.post(f"/api/projects/{pid}/audio/apply-alignment", json={"session_id": "nonexistent.mp3", "alignments": []}),
        {400},
    )
    check("POST /api/projects/{pid}/cover/suggest", client.post(f"/api/projects/{pid}/cover/suggest", json={}), {200})
    check("POST /api/projects/{pid}/cover/generate", client.post(f"/api/projects/{pid}/cover/generate", json={"prompt": "test cover"}), {200})
    check("POST /api/projects/{pid}/preview-frame", client.post(f"/api/projects/{pid}/preview-frame", json={"shot_index": 0}), {200})
    check("POST /api/projects/{pid}/export/jianying", client.post(f"/api/projects/{pid}/export/jianying", json={}), {200})

    # Standalone tools aliases
    check("POST /api/tools/image/generate", client.post("/api/tools/image/generate", json={"prompt": "test", "aspect_ratio": "9:16"}), {200})
    check("POST /api/tools/audio/generate", client.post("/api/tools/audio/generate", json={"text": "hello", "voice": "alloy", "speed": 1.0}), {200})
    check(
        "POST /api/tools/subtitle/transcribe",
        client.post(
            "/api/tools/subtitle/transcribe",
            files={"file": ("test.mp3", b"fake-audio", "audio/mpeg")},
            data={"calibrate_mode": "none", "reference_text": "hello", "remove_punctuation": "true"},
        ),
        {200},
    )
    check(
        "POST /api/tools/subtitle/calibrate",
        client.post("/api/tools/subtitle/calibrate", json={"cues": [], "mode": "local", "reference_text": "test"}),
        {200},
    )
    check(
        "POST /api/tools/subtitle/match-project",
        client.post(
            "/api/tools/subtitle/match-project",
            data={"project_id": pid, "cues": json.dumps([{"start": 0, "end": 2.5, "text": "第一句字幕"}])},
        ),
        {200},
        lambda r: (r.json().get("ok") is True and "project" in r.json(), r.text[:200]),
    )

    # Cleanup test project
    check("DELETE /api/projects/{pid}", client.delete(f"/api/projects/{pid}"), {200})

print(f"\n=== API ALIGNMENT AUDIT: {len(results) - len(failures)}/{len(results)} PASSED ===")
for status, msg in results:
    print(f"  [{status}] {msg}")

if failures:
    print("\nFAILURES:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
