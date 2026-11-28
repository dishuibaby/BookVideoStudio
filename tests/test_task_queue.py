"""Exercise task queue and journal contracts using an isolated local store."""

import asyncio
import os
import sys
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

workspace = Path(__file__).resolve().parent.parent
scratch = workspace / "tmp"
scratch.mkdir(exist_ok=True)
root = Path(mkdtemp(prefix="task-queue-", dir=scratch))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import core_bridge
from core_bridge import TaskManager


async def verify_queue_contract():
    history = root / "journal"
    tasks = TaskManager(history)
    release_image = asyncio.Event()
    release_audio = asyncio.Event()

    async def generate(token, update):
        update("rendering", phase="render", percent=50, work=(1, 2, "images"))
        await release_image.wait()
        token.check()
        return {"image": "fixture"}

    async def align(_token, _update):
        await release_audio.wait()
        return {"audio": "fixture"}

    async def wait_for(task_id, status):
        async with asyncio.timeout(5):
            while True:
                row = tasks.get(task_id)
                if row["status"] == status:
                    return row
                await asyncio.sleep(0)

    project = "sample"
    image_task = {"project_id": project, "lane": "image", "operation": "single"}
    first = tasks.submit("images", generate, **image_task)
    assert first["status"] == "running"
    assert tasks.submit("images", generate, **image_task)["id"] == first["id"]
    waiting = tasks.submit("images", generate, duplicate_policy="wait", **image_task)
    assert waiting["status"] == "queued" and waiting["id"] != first["id"]
    assert waiting["waiting_for"] == [
        {"id": first["id"], "type": "images", "operation": "single", "status": "running"},
    ]

    replacement = tasks.submit("images", generate, duplicate_policy="replace", **image_task)
    assert replacement["status"] == "queued"
    assert tasks.get(waiting["id"])["status"] == "cancelled"
    assert tasks.get(first["id"])["status"] == "running"
    audio = tasks.submit("audio", align, project_id=project, lane="audio")
    assert audio["status"] == "running"
    await asyncio.sleep(0)
    assert tasks.get(first["id"])["work"] == {"completed": 1, "total": 2, "unit": "images"}

    assert tasks.cancel(first["id"])["status"] == "cancelling"
    assert tasks.project_busy(project)
    active = tasks.active_for_project(project)
    assert [row["id"] for row in active] == [first["id"], replacement["id"], audio["id"]]
    active[0]["phases"].clear()
    assert tasks.get(first["id"])["phases"] == ["render"]

    release_image.set()
    cancelled = await wait_for(first["id"], "cancelled")
    assert cancelled["result"] is None
    completed = await wait_for(replacement["id"], "succeeded")
    assert completed["result"] == {"image": "fixture"} and completed["percent"] == 100
    assert tasks.project_busy(project)

    release_audio.set()
    await wait_for(audio["id"], "succeeded")
    assert not tasks.project_busy(project)
    restored = TaskManager(history)
    assert restored.get(replacement["id"]) == completed
    assert {row["id"]: row for row in restored.list_all(project_id=project)} == {
        row["id"]: row for row in tasks.list_all(project_id=project)
    }
    assert restored.list_all(project_id="other") == []
    print("PASS: task queue policies, independent lanes, cooperative cancellation and journal reads")


async def verify_failed_exception_formatting():
    history = root / "failure-journal"
    tasks = TaskManager(history)

    class BrokenError(Exception):
        def __str__(self):
            raise ValueError("fixture formatter failed")

    async def broken(_token, _update):
        raise BrokenError()

    async def followup(_token, _update):
        return {"finished": True}

    first = tasks.submit("broken-format", broken, project_id="format-test")
    queued = tasks.submit("next-task", followup, project_id="format-test")
    assert queued["status"] == "queued"
    await asyncio.sleep(0)
    terminal = tasks.get(first["id"])
    assert terminal["status"] == "failed" and terminal["error"] == "BrokenError", terminal
    assert terminal["message"] == "失败：BrokenError"
    assert TaskManager(history).get(first["id"]) == terminal
    await asyncio.sleep(0)
    assert tasks.get(queued["id"])["status"] == "succeeded"
    assert not tasks.project_busy("format-test")
    print("PASS: error formatting failure is persisted and releases the task lane")


async def verify_serializable_task_results():
    history = root / "result-journal"
    tasks = TaskManager(history)
    for value in (float("nan"), float("inf"), root, chr(0xD800)):
        async def invalid_result(_token, _update):
            return {"value": value}

        submission = tasks.submit("invalid-result", invalid_result, project_id="format-test")
        await asyncio.sleep(0)
        terminal = tasks.get(submission["id"])
        assert terminal["status"] == "failed" and terminal["result"] is None, terminal
        assert "请核对项目" in terminal["error"]
        assert TaskManager(history).get(submission["id"]) == terminal
    print("PASS: invalid results stay readable in live and recovered task records")


async def verify_terminal_record_retry():
    history = root / "retry-journal"
    tasks = TaskManager(history)
    observed = []
    write_json = core_bridge.atomic_json

    def temporarily_locked(path, record):
        if record["status"] == "succeeded":
            observed.append(path)
            if len(observed) == 1:
                raise PermissionError("fixture Windows journal lock")
        write_json(path, record)

    async def complete(_token, _update):
        return {"value": 42}

    with patch.object(core_bridge, "atomic_json", side_effect=temporarily_locked):
        submitted = tasks.submit("terminal-retry", complete, project_id="retry-test")
        await asyncio.sleep(0)
    terminal = tasks.get(submitted["id"])
    assert terminal["status"] == "succeeded" and terminal["result"] == {"value": 42}
    assert observed == [history / f"{submitted['id']}.json"] * 2
    assert TaskManager(history).get(submitted["id"]) == terminal
    assert not tasks.project_busy("retry-test")
    print("PASS: a transient task-journal lock is retried and the complete result survives restart")


def verify_legacy_task_recovery():
    from app.core import now, uid

    history = root / "legacy-recovery-journal"
    fixtures = {}
    for status in (["broken-status"], "PENDING", "pending", "queued", "RUNNING", "cancelling", "SUCCESS"):
        record = {"id": uid(), "status": status, "created": now(), "message": "historical record"}
        fixtures[record["id"]] = record
        core_bridge.atomic_json(history / f"{record['id']}.json", record)

    tasks = TaskManager(history)
    tasks.recover()
    restored = TaskManager(history)
    for task_id, previous in fixtures.items():
        record = restored.get(task_id)
        if previous["status"] == ["broken-status"] or previous["status"] == "SUCCESS":
            assert record == previous
        else:
            assert record["status"] == "interrupted"
            assert record["created"] == previous["created"]
            assert "手动重试" in record["message"]
    print("PASS: legacy active tasks recover without losing terminal or malformed journal records")


def verify_task_history_skips_unreadable_files():
    from app.core import uid

    history = root / "incomplete-history"
    write_json = core_bridge.atomic_json
    records = []
    for index in (1, 2):
        row = {"id": uid(), "status": "succeeded", "created": f"2026-11-28T00:00:0{index}Z", "project_id": "visible"}
        path = history / f"{row['id']}.json"
        write_json(path, row)
        os.utime(path, (1000 + index, 1000 + index))
        records.append(row)

    malformed = history / f"{uid()}.json"
    malformed.write_text('{"unfinished":', encoding="utf-8")
    os.utime(malformed, (2000, 2000))
    tasks = TaskManager(history)
    assert tasks.list_all(limit=2) == records[::-1]

    missing = history / f"{uid()}.json"
    missing.write_text("{}", encoding="utf-8")
    stat_file = Path.stat

    def stat_with_missing_file(path, *args, **kwargs):
        if path == missing:
            raise FileNotFoundError("fixture journal disappeared after enumeration")
        return stat_file(path, *args, **kwargs)

    with patch.object(Path, "stat", stat_with_missing_file):
        assert tasks.list_all(limit=2) == records[::-1]
        assert tasks.list_all(limit=2, project_id="visible") == records[::-1]
    print("PASS: unreadable journal files do not hide valid task history")


if __name__ == "__main__":
    asyncio.run(verify_queue_contract())
    asyncio.run(verify_failed_exception_formatting())
    asyncio.run(verify_serializable_task_results())
    asyncio.run(verify_terminal_record_retry())
    verify_legacy_task_recovery()
    verify_task_history_skips_unreadable_files()
