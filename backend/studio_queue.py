"""Durable execution records for the local Studio process."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections import OrderedDict, deque
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class TaskSubmission:
    request: dict
    signature: str
    queue: QueueStore
    check_input: Callable[[], bool]
    restore_id: str = ""
    kind: str = ""
    resume_attempt: str = ""


submission = ContextVar[TaskSubmission | None]("studio_queue_submission", default=None)
plan_step = ContextVar[tuple[str, str] | None]("studio_queue_plan_step", default=None)


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


class QueueStore:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS queue_task (
                    sequence INTEGER PRIMARY KEY,
                    id TEXT NOT NULL UNIQUE,
                    type TEXT NOT NULL,
                    project_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    request TEXT NOT NULL,
                    signature TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    record TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS queue_task_status ON queue_task(status, sequence);
                CREATE INDEX IF NOT EXISTS queue_task_project ON queue_task(project_id, sequence);
                CREATE TABLE IF NOT EXISTS queue_plan (
                    sequence INTEGER PRIMARY KEY,
                    id TEXT NOT NULL UNIQUE,
                    project_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    record TEXT NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS queue_plan_active_project
                    ON queue_plan(project_id)
                    WHERE status NOT IN ('succeeded', 'cancelled');
            """)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def task(self, task_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM queue_task WHERE id=?", (task_id,)).fetchone()
        return self._task_row(row) if row else None

    @staticmethod
    def _task_row(row):
        return {**dict(row), "request": json.loads(row["request"]), "record": json.loads(row["record"])}

    def unfinished_tasks(self):
        with self.connect() as db:
            rows = db.execute("SELECT * FROM queue_task WHERE status IN ('queued', 'running', 'cancelling') ORDER BY sequence")
            return [self._task_row(row) for row in rows]

    def recent_tasks(self, limit=50):
        with self.connect() as db:
            rows = db.execute("SELECT record FROM queue_task ORDER BY sequence DESC LIMIT ?", (limit,))
            return [json.loads(row["record"]) for row in rows]

    def put_task(self, record, request, signature):
        with self.connect() as db:
            db.execute(
                """INSERT INTO queue_task(id,type,project_id,operation,request,signature,status,record)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (record["id"], record["type"], record["project_id"], record["operation"],
                 _json(request), signature, "queued", _json(record)),
            )
            if link := request.get("plan_step"):
                row = db.execute("SELECT record FROM queue_plan WHERE id=?", (link[0],)).fetchone()
                if row:
                    plan = json.loads(row["record"])
                    plan["jobs"][link[1]] = {"id": record["id"], "step": link[1], "type": record["type"]}
                    db.execute("UPDATE queue_plan SET record=? WHERE id=?", (_json(plan), link[0]))

    def active_plan(self, project_id):
        with self.connect() as db:
            row = db.execute(
                "SELECT record FROM queue_plan WHERE project_id=? AND status NOT IN ('succeeded','cancelled')",
                (project_id,),
            ).fetchone()
        return json.loads(row["record"]) if row else None

    def save_task(self, record, *, claimed=False):
        with self.connect() as db:
            db.execute(
                "UPDATE queue_task SET status=?, record=?, attempts=attempts+? WHERE id=?",
                (record["status"], _json(record), int(claimed), record["id"]),
            )

    def restore_task(self, task_id, status, message):
        task = self.task(task_id)
        if task:
            task["record"].update(status=status, message=message, updated=_stamp())
            self.save_task(task["record"])

    def matching_task(self, project_id, task_type, operation, signature):
        with self.connect() as db:
            row = db.execute(
                """SELECT record FROM queue_task WHERE project_id=? AND type=? AND operation=? AND signature=?
                   AND status IN ('queued','running','cancelling') ORDER BY sequence LIMIT 1""",
                (project_id, task_type, operation, signature),
            ).fetchone()
        return json.loads(row["record"]) if row else None

    def submit_plan(self, plan):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT record FROM queue_plan WHERE project_id=? AND status NOT IN ('succeeded','cancelled')",
                (plan["project_id"],),
            ).fetchone()
            if row:
                return json.loads(row["record"])
            db.execute("INSERT INTO queue_plan(id,project_id,status,record) VALUES(?,?,?,?)",
                       (plan["id"], plan["project_id"], plan["status"], _json(plan)))
        return plan

    def plan(self, plan_id):
        with self.connect() as db:
            row = db.execute("SELECT record FROM queue_plan WHERE id=?", (plan_id,)).fetchone()
        return json.loads(row["record"]) if row else None

    def plans(self, *, active=False, limit=50):
        with self.connect() as db:
            if active:
                rows = db.execute(
                    "SELECT record FROM queue_plan WHERE status NOT IN ('succeeded','cancelled') ORDER BY sequence"
                )
            else:
                rows = db.execute("SELECT record FROM queue_plan ORDER BY sequence DESC LIMIT ?", (limit,))
            return [json.loads(row["record"]) for row in rows]

    def save_plan(self, plan):
        plan["updated"] = _stamp()
        with self.connect() as db:
            db.execute("UPDATE queue_plan SET status=?,record=? WHERE id=?",
                       (plan["status"], _json(plan), plan["id"]))


class FairSlots:
    """Grant parallel permits by rotating nonempty submission groups."""

    def __init__(self):
        self.active = 0
        self.groups = OrderedDict()

    def _start_ready(self, limit):
        choices = len(self.groups)
        for _ in range(choices):
            if self.active >= limit():
                break
            group, waiters = self.groups.popitem(last=False)
            while waiters and waiters[0].cancelled():
                waiters.popleft()
            if waiters:
                permit = waiters.popleft()
                self.active += 1
                permit.set_result(None)
            if waiters:
                self.groups[group] = waiters

    @asynccontextmanager
    async def acquire(self, group: str, limit: Callable[[], int], check: Callable[[], None]):
        permit = asyncio.get_running_loop().create_future()
        self.groups.setdefault(group, deque()).append(permit)
        self._start_ready(limit)
        try:
            while not permit.done():
                check()
                await asyncio.wait((permit,), timeout=.2)
                self._start_ready(limit)
            check()
            yield
        finally:
            if permit.done() and not permit.cancelled():
                self.active -= 1
            else:
                permit.cancel()
            self._start_ready(limit)
