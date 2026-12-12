"""Archive badges follow successful asset archives and live copy links."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parents[1]
root = Path(tempfile.mkdtemp(prefix="archive-status-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))
import server


def run_tests():
    server.store.set_setting("archive_root", str(root / "archives"))
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

        def create(title):
            return client.post("/api/projects", json={"title": title, "original_text": "原文"}).raise_for_status().json()["project"]

        def counts():
            doc = client.get("/api/copy-library").raise_for_status().json()["documents"][0]
            return doc["archived_project_count"], doc["linked_project_count"]

        first, second = create("上集"), create("下集")
        a, b = first["id"], second["id"]
        route = f"/api/projects/{a}"
        doc_id = client.post(route + "/copy-library/send", json={"updated": first["updated"]}).raise_for_status().json()["document_id"]
        # Legacy projects can still share a manuscript until the next association change.
        server.store.set_setting(f"studio_copy_links:{b}", {"documents": [doc_id]})
        assert first["archive_dir"] and counts() == (0, 2)
        with patch.object(server, "archive_project_assets", side_effect=OSError("failed")) as archive:
            try:
                assert client.post(route + "/archive-assets").is_error
            except OSError:
                pass
            archive.assert_called_once()
        assert counts() == (0, 2)
        server.store.set_setting(f"studio_archive_path:{a}", str(root / "materials-1234567812345678"))
        assert counts() == (0, 2)
        client.post(route + "/archive-assets").raise_for_status()
        assert counts() == (1, 2)
        for url in ("/api/projects", "/api/projects/page?include_preflight=false"):
            rows = client.get(url).raise_for_status().json()["projects"]
            assert {p["id"]: p["archived"] for p in rows} == {a: True, b: False}
        linked = client.get(f"/api/copy-library/{doc_id}").raise_for_status().json()["projects"]
        assert {p["id"]: p["archived"] for p in linked} == {a: True, b: False}
        client.post(f"/api/projects/{b}/archive-assets").raise_for_status()
        assert counts() == (2, 2)
        client.delete(route + "/copy-library/link/" + doc_id).raise_for_status()
        assert counts() == (1, 1)


if __name__ == "__main__":
    run_tests()
