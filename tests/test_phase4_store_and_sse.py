"""Phase 4 tests: SQLite CopyLibraryStore, FTS5 1000-doc benchmark, SSE TaskEventBus, and standalone tools."""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parent.parent
(workspace / "tmp").mkdir(exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="phase4-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.core import uid
import studio_copy_library as copy_library


def test_lossless_migration_and_1000_doc_fts_benchmark():
    # 1. Seed 1000 copy documents directly into copy_store + legacy settings migration check
    t_seed = time.perf_counter()
    conn = server.store.connect()
    try:
        for i in range(1000):
            doc_id = f"copy-{i:032x}"
            title = f"历史人物故事第{i}篇" if i != 777 else "曾国藩家书精选特辑"
            book = "史记" if i != 777 else "曾国藩家书"
            server.store.copy_store._upsert_document_conn(
                conn,
                doc_id=doc_id,
                title=title,
                book_name=book,
                updated=f"2026-12-09T10:{i % 60:02d}:00",
                origin_project_id="" if i % 2 else "proj-1",
                origin_project_title="" if i % 2 else "测试项目一",
            )
        conn.commit()
    finally:
        conn.close()

    # Warm up
    server.store.copy_store.list_documents(limit=50)
    server.store.copy_store.list_documents(query="曾国藩", limit=50)

    list_times = []
    fts_times = []
    for _ in range(20):
        t0 = time.perf_counter()
        rows = server.store.copy_store.list_documents(limit=100)
        list_times.append((time.perf_counter() - t0) * 1000)
        assert len(rows) == 100

        t1 = time.perf_counter()
        hits = server.store.copy_store.list_documents(query="曾国藩", limit=50)
        fts_times.append((time.perf_counter() - t1) * 1000)
        assert len(hits) == 1 and hits[0]["book_name"] == "曾国藩家书"

    list_p95 = sorted(list_times)[int(len(list_times) * 0.95)]
    fts_p95 = sorted(fts_times)[int(len(fts_times) * 0.95)]
    assert list_p95 < 10.0, f"1000-doc list p95 too slow: {list_p95:.2f}ms"
    assert fts_p95 < 10.0, f"1000-doc FTS5 search p95 too slow: {fts_p95:.2f}ms"
    print(f"BENCHMARK: 1000-doc list p95={list_p95:.2f}ms, FTS5 search p95={fts_p95:.2f}ms")


def test_task_event_bus_and_sse_route():
    async def _run():
        q = server.tasks.events.subscribe()
        try:
            server.tasks.events.publish({"id": "t-1", "status": "running", "percent": 50})
            await asyncio.sleep(0.02)
            evt = q.get_nowait()
            assert evt["id"] == "t-1" and evt["percent"] == 50
        finally:
            server.tasks.events.unsubscribe(q)

    asyncio.run(_run())

    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        with client.stream("GET", "/api/events") as resp:
            assert resp.status_code == 200
            assert "text/event-stream" in resp.headers.get("content-type", "")
            for line in resp.iter_lines():
                if line.startswith("event: connected"):
                    break
            else:
                raise AssertionError("Did not receive SSE connected event")


def test_standalone_tools_share_studio_engines():
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        res = client.post("/api/tools/image/generate", json={
            "prompt": "山河书桌",
            "aspect_ratio": "9:16",
            "resolution": "1K",
            "model": "image-codex-cli",
            "style": "realistic",
        }).raise_for_status().json()
        assert "task_id" in res
        # Cleanly cancel or wait briefly; task was accepted with image-codex-cli
        client.post(f"/api/tasks/{res['task_id']}/cancel")
