"""Home requests search the library and inspect only the selected page."""

import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

workspace = Path(__file__).resolve().parent.parent
root = Path(tempfile.mkdtemp(prefix="paging-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.core import Project, Shot
from fastapi.testclient import TestClient


def run_tests():
    dated = "2026-12-08T08:00:00+00:00"
    rows = []
    for i in range(51):
        project = Project(id=f"{i:032x}", title=f"项目 {i:02d}", updated=dated,
                          book_name="Épopée 100%" if i == 0 else "")
        project.shots = [Shot(text="sample", image=str(root / f"{i}.png"), duration_us=1_000_000)]
        rows.append((project.id, project.title, project.updated, json.dumps(project.snapshot())))
    with server.store.connect() as connection:
        connection.executemany("INSERT INTO projects(id,title,updated,data) VALUES(?,?,?,?)", rows)

    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        path = "/api/projects/page"
        checked = set()
        original = Path.is_file

        def is_file(media):
            if media.parent == root and media.suffix == ".png":
                checked.add(media.name)
            return original(media)

        with patch.object(Path, "is_file", is_file):
            first = client.get(path).raise_for_status().json()
        assert (first["page"], first["page_size"], first["total"], first["total_pages"]) == (1, 25, 51, 3)
        assert [project["id"] for project in first["projects"]] == [f"{i:032x}" for i in range(50, 25, -1)]
        assert checked == {f"{i}.png" for i in range(26, 51)}
        with patch.object(server, "_draft_blockers", side_effect=AssertionError("summary ran export preflight")):
            summary_page = client.get(path, params={"include_preflight": "false"}).raise_for_status().json()
        assert summary_page["total"] == first["total"]
        assert [dict(project, export_blockers=None) for project in first["projects"]] == summary_page["projects"]
        last = client.get(path, params={"page": 3}).raise_for_status().json()
        assert [project["id"] for project in last["projects"]] == [f"{0:032x}"]
        found = client.get(path, params={"page": 3, "q": "  ÉPOPÉE 100%  "}).raise_for_status().json()
        assert (found["page"], found["total"]) == (1, 1) and found["projects"] == last["projects"]
        assert client.get(path, params={"q": "_"}).raise_for_status().json()["total"] == 0
        assert client.get(path, params={"page_size": 101}).status_code == 422
        assert len(client.get("/api/projects").raise_for_status().json()["projects"]) == 51

        with server.store.connect() as connection:
            connection.execute("UPDATE projects SET data=? WHERE id=?", ("broken snapshot", f"{0:032x}"))
        damaged = client.get(path, params={"q": "项目 00"}).raise_for_status().json()
        assert damaged["total"] == 1 and damaged["projects"][0]["export_blockers"]
        with server.store.connect() as connection:
            connection.execute("DELETE FROM projects WHERE id=?", (f"{0:032x}",))
        clamped = client.get(path, params={"page": 3}).raise_for_status().json()
        assert (clamped["page"], clamped["total"], len(clamped["projects"])) == (2, 50, 25)

        with server.tasks._lock:
            server.tasks._tasks["other-page"] = {
                "id": "other-page", "status": "succeeded", "created": dated,
                "project_id": f"{1:032x}", "type": "images", "operation": "selected",
                "result": {"project": {"title": "Full result", "shots": [
                    {"id": "unselected", "image_url": "/api/media?path=wrong"},
                    {"id": "selected", "image_url": "/api/media?path=right"},
                ]}, "errors": [{"message": "retry"}]},
            }
        queue = client.get("/api/tasks", params={"include_project_titles": True}).raise_for_status().json()
        assert queue["project_titles"] == {f"{1:032x}": "项目 01"}
        assert queue["tasks"][0]["result"]["project"]["title"] == "Full result"
        summary = client.get("/api/tasks", params={"summary": True}).raise_for_status().json()
        assert summary["tasks"][0]["result"] == {"errors": [{"message": "retry"}]}
        assert summary["tasks"][0]["preview"] == {"kind": "images", "urls": ["/api/media?path=right"]}
        full = client.get("/api/tasks/other-page").raise_for_status().json()
        assert full["result"] == queue["tasks"][0]["result"]


if __name__ == "__main__":
    run_tests()
    print("PASS: paged projects, full-library search, page-only preflight, stable order and queue titles")
