"""Tests for syncing archive directory names when project title changes."""
import os
from pathlib import Path
import sys
import tempfile

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(workspace / "backend"))
(workspace / "tmp").mkdir(exist_ok=True)
root = tempfile.mkdtemp(prefix="archive-rename-test-", dir=workspace / "tmp")
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = root

import server
import studio_archive
from app.core import Project


def run_tests():
    archive_root = Path(root) / "archives"
    archive_root.mkdir(parents=True, exist_ok=True)
    store = server.store

    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        client.put("/api/settings", json={"archive_root": str(archive_root)}).raise_for_status()

        # 1. Create project, archive assets, then rename -> dated archive dir & paths must update
        res1 = client.post("/api/projects", json={"title": "旧项目名称"}).raise_for_status().json()["project"]
        pid1 = res1["id"]
        old_dir = Path(res1["archive_dir"])
        assert old_dir.is_dir() and old_dir.name.endswith("旧项目名称"), old_dir

        arch_res = client.post(f"/api/projects/{pid1}/archive-assets").raise_for_status().json()
        assert Path(arch_res["archive_dir"]) == old_dir
        assert (old_dir / "基本信息.md").is_file()

        upd1 = client.put(
            f"/api/projects/{pid1}",
            json={"title": "新项目名称", "updated": arch_res["project"]["updated"]},
        ).raise_for_status().json()["project"]
        new_dir = Path(upd1["archive_dir"])
        assert new_dir.is_dir() and new_dir.name.endswith("新项目名称"), new_dir
        assert new_dir.parent == old_dir.parent
        assert not old_dir.exists()
        assert (new_dir / "基本信息.md").is_file()
        assert Path(upd1["archive_path"]) == new_dir

        # 2. Second project renamed to same title on same day -> auto-disambiguated without overwriting first
        res2 = client.post("/api/projects", json={"title": "第二个项目"}).raise_for_status().json()["project"]
        pid2 = res2["id"]
        old_dir2 = Path(res2["archive_dir"])
        upd2 = client.put(
            f"/api/projects/{pid2}",
            json={"title": "新项目名称", "updated": res2["updated"]},
        ).raise_for_status().json()["project"]
        new_dir2 = Path(upd2["archive_dir"])
        assert new_dir2.is_dir() and new_dir2 != new_dir
        assert pid2[:8] in new_dir2.name
        assert not old_dir2.exists()
        assert (new_dir / "基本信息.md").is_file()

        # 3. Case-only rename on Windows NTFS
        upd3 = client.put(
            f"/api/projects/{pid1}",
            json={"title": "abcBook", "updated": upd1["updated"]},
        ).raise_for_status().json()["project"]
        case_dir_1 = Path(upd3["archive_dir"])
        assert case_dir_1.name.endswith("abcBook")
        upd4 = client.put(
            f"/api/projects/{pid1}",
            json={"title": "ABCBook", "updated": upd3["updated"]},
        ).raise_for_status().json()["project"]
        case_dir_2 = Path(upd4["archive_dir"])
        assert case_dir_2.name.endswith("ABCBook")
        assert (case_dir_2 / "基本信息.md").is_file()

        # 4. Materials archive folder (<title>-<pid[:8]>/materials-xxxx) renames cleanly too
        proj_m = Project(title="素材旧名")
        store.save(proj_m)
        mat_dir = studio_archive.project_archive_directory(archive_root, proj_m.title, proj_m.id) / "materials-1234abcd"
        mat_dir.mkdir(parents=True, exist_ok=True)
        (mat_dir / "001-image.png").write_bytes(b"png")
        store.set_setting(f"studio_archive_path:{proj_m.id}", str(mat_dir))

        upd_m = client.put(
            f"/api/projects/{proj_m.id}",
            json={"title": "素材新名", "updated": proj_m.updated},
        ).raise_for_status().json()["project"]
        expected_mat_parent = studio_archive.project_archive_directory(archive_root, "素材新名", proj_m.id)
        assert Path(upd_m["archive_path"]) == expected_mat_parent / "materials-1234abcd"
        assert (expected_mat_parent / "materials-1234abcd" / "001-image.png").is_file()
        assert not studio_archive.project_archive_directory(archive_root, "素材旧名", proj_m.id).exists()

    print("OK: all archive rename tests passed")


if __name__ == "__main__":
    run_tests()
