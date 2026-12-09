"""Verify that revisions and associations never mutate live production drafts implicitly."""
import hashlib
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parent.parent
(workspace / "tmp").mkdir(exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="copy-library-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.core import Project, Shot


def ready(client, response):
    task_id = response.raise_for_status().json()["task_id"]
    for _ in range(150):
        result = client.get(f"/api/tasks/{task_id}").raise_for_status().json()
        if result["status"] not in {"queued", "running", "cancelling"}:
            assert result["status"] == "succeeded", result.get("error")
            return result
        time.sleep(.025)
    raise AssertionError("Task did not finish")


def fake_wenpp(source, working, **_kwargs):
    return {"status": "completed", "passed": True, "similarity": 6,
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
            "copy_sha256": hashlib.sha256(working.encode()).hexdigest()}


with TestClient(server.app, base_url="http://127.0.0.1") as client:
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
    production = Project(title="已有分镜的项目", original_text="原始文案。", working_text="旧稿仍要保留。")
    shot = Shot(text=production.working_text, image=str(root / "scene.png"), audio=str(root / "voice.wav"))
    production.shots = [shot]
    server.store.save(production)
    server.store.save_copy_review(production, production.working_text, None)
    other = Project(title="第二个项目", original_text="不同的原稿。", working_text="第二个项目的旧稿。")
    server.store.save(other)
    project_route = f"/api/projects/{production.id}"
    other_route = f"/api/projects/{other.id}"

    sent = client.post(project_route + "/copy-library/send", json={"updated": production.updated}).raise_for_status().json()
    assert sent["project"]["working_text"] == production.working_text
    assert sent["project"]["shots"][0]["id"] == shot.id
    document_id = sent["document_id"]
    document_route = f"/api/projects/{document_id}"
    library_route = f"/api/copy-library/{document_id}"
    assert client.get("/api/projects/page").json()["total"] == 2
    assert client.get("/api/copy-library/targets").json()["projects"][0]["id"] == production.id
    assert client.post(document_route + "/shots/split").status_code == 404
    assert client.delete(document_route).status_code == 404
    library = client.get(library_route).raise_for_status().json()
    first = library["versions"][0]
    assert library["projects"][0]["id"] == production.id
    assert library["project"]["shots"] == []
    assert first["number"] == 1
    assert client.post(project_route + "/copy-library/send", json={"updated": sent["project"]["updated"]}).json()["document_id"] == document_id

    linked = client.post(other_route + "/copy-library/link", json={
        "document_id": document_id, "updated": other.updated,
    }).raise_for_status().json()["project"]
    assert linked["working_text"] == other.working_text
    assert client.get(library_route).json()["projects"][0]["active"] is None

    second_text = "改好的第二版。\n\n继续生产前先核对正文。"
    edited = client.put(document_route, json={
        "updated": library["project"]["updated"], "working_text": second_text,
    }).raise_for_status().json()["project"]
    with patch.object(server.studio_wenpp, "run_wenpp_check", fake_wenpp):
        ready(client, client.post(document_route + "/copy/wenpp-check"))
    second = client.post(library_route + "/versions", json={
        "name": "新版", "updated": edited["updated"],
    }).raise_for_status().json()["version"]
    saved_library = client.get(library_route).raise_for_status().json()
    returned = client.post(library_route + "/versions", json={
        "name": "二创回稿", "updated": saved_library["project"]["updated"], "reuse_latest": True,
    }).raise_for_status().json()["version"]
    assert returned["id"] == second["id"] and len(client.get(library_route).json()["versions"]) == 2
    assert not any(item["id"] == document_id for item in client.get("/api/projects/page").json()["projects"])
    assert client.get(library_route + "/versions/" + first["id"]).json()["working_text"] == production.working_text
    assert client.get(project_route).json()["project"]["working_text"] == production.working_text
    assert client.post(project_route + "/copy-library/adopt", json={
        "document_id": document_id, "version_id": second["id"], "updated": production.updated,
    }).status_code == 409

    received = client.post(project_route + "/copy-library/adopt", json={
        "document_id": document_id, "version_id": second["id"], "updated": sent["project"]["updated"],
    }).raise_for_status().json()["project"]
    assert received["working_text"] == second_text and received["original_text"] == production.original_text
    assert not received["copy_review"] and received["wenpp_check"]["passed"]
    assert received["shots"][0]["id"] == shot.id
    assert received["shots"][0]["image"] == shot.image and received["shots"][0]["audio"] == shot.audio
    received_other = client.post(other_route + "/copy-library/adopt", json={
        "document_id": document_id, "version_id": first["id"], "updated": linked["updated"],
    }).raise_for_status().json()["project"]
    assert received_other["working_text"] == production.working_text and received_other["original_text"] == other.original_text
    assert not received_other["wenpp_check"]
    assert client.get(project_route).json()["project"]["working_text"] == second_text
    assert client.get("/api/copy-library", params={"project_id": production.id}).json()["relation"]["active"]["version_id"] == second["id"]

    changed = client.put(project_route, json={
        "updated": received["updated"], "original_text": "补充的原稿。", "working_text": "带到二创的项目最新稿。",
    }).raise_for_status().json()["project"]
    carried = client.post(project_route + "/copy-library/send", json={
        "updated": changed["updated"], "carry_current": True,
    }).raise_for_status().json()
    assert carried["document_id"] != document_id
    carried_doc = client.get("/api/copy-library/" + carried["document_id"]).json()["project"]
    assert (carried_doc["original_text"], carried_doc["working_text"]) == (changed["original_text"], changed["working_text"])
    assert client.get(library_route).json()["project"]["working_text"] == second_text
    assert client.post(project_route + "/copy-library/send", json={
        "updated": carried["project"]["updated"], "carry_current": True,
    }).raise_for_status().json()["document_id"] == carried["document_id"]

    independent = client.post("/api/copy-library", json={"title": "独立新稿", "original_text": "一篇独立原稿。"}).raise_for_status().json()
    assert not client.get("/api/copy-library/" + independent["document_id"]).json()["projects"]
    assert client.get("/api/projects/page").json()["total"] == 2

    # Test project grouping, in-place version overwrite, 409 stale guard, and cover title sync
    lib_list = client.get("/api/copy-library").raise_for_status().json()
    assert len(lib_list["groups"]["project_groups"]) >= 1
    assert any(d["id"] == independent["document_id"] for d in lib_list["groups"]["standalone"])
    v2_detail = client.get(f"{library_route}/versions/{second['id']}").raise_for_status().json()
    overwritten = client.put(f"{library_route}/versions/{second['id']}", json={
        "working_text": "原位覆盖后的第二版正文。",
        "revision_hash": v2_detail["revision_hash"],
        "cover_main_title": "覆盖封面大字",
        "cover_sub_title": "覆盖封面小字",
    }).raise_for_status().json()
    assert overwritten["summary"]["number"] == 2 and overwritten["summary"]["review_stale"] is True
    assert client.put(f"{library_route}/versions/{second['id']}", json={
        "working_text": "陈旧哈希应被拒绝",
        "revision_hash": v2_detail["revision_hash"],
    }).status_code == 409
    latest_proj_updated = client.get(project_route).json()["project"]["updated"]
    assert client.post(project_route + "/copy-library/adopt", json={
        "document_id": document_id, "version_id": second["id"],
        "revision_hash": v2_detail["revision_hash"],
        "updated": latest_proj_updated,
    }).status_code == 409
    adopted_cover = client.post(project_route + "/copy-library/adopt", json={
        "document_id": document_id, "version_id": second["id"],
        "revision_hash": overwritten["summary"]["revision_hash"],
        "updated": latest_proj_updated,
        "apply_cover_titles": True,
    }).raise_for_status().json()["project"]
    assert adopted_cover["intake_info"]["cover_main_title"] == "覆盖封面大字"
    assert adopted_cover["intake_info"]["cover_sub_title"] == "覆盖封面小字"

print("PASS: independent documents, send, link, immutable versions, exact WenPP evidence, safe adoption, retained assets")
