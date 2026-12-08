"""Register replayable task routes and restore their durable receipts."""

from __future__ import annotations

import asyncio
import inspect
import logging
from functools import wraps

from studio_queue import TaskSubmission, plan_step, submission

log = logging.getLogger(__name__)


class QueueDispatch:
    def __init__(self, tasks, fingerprint, reconcile, prepare, resume_provider):
        self.tasks = tasks
        self.fingerprint = fingerprint
        self.reconcile = reconcile
        self.prepare = prepare
        self.resume_provider = resume_provider
        self.handlers = {}

    def operation(self, kind, fields=""):
        accepted = frozenset(fields.split())

        def decorate(handler):
            signature = inspect.signature(handler)

            async def run(args, restore=None):
                queue = self.tasks.queue
                if restore:
                    expected, request = restore["signature"], restore["request"]
                else:
                    expected, outputs = self.prepare(kind, args)
                    request = {"args": args, "outputs": outputs, "plan_step": plan_step.get()}

                def input_matches():
                    return self.fingerprint(kind, args) == expected

                spec = TaskSubmission(request, expected, queue, input_matches,
                                      restore["id"] if restore else "", kind,
                                      restore.get("resume_attempt", "") if restore else "")
                context = submission.set(spec)
                try:
                    return await handler(**args)
                finally:
                    submission.reset(context)

            self.handlers[kind] = run

            @wraps(handler)
            async def endpoint(*args, **kwargs):
                params = dict(signature.bind(*args, **kwargs).arguments)
                if "payload" in signature.parameters:
                    payload = params.get("payload")
                    params["payload"] = {key: value for key, value in (payload or {}).items() if key in accepted}
                return await run(params)

            return endpoint
        return decorate

    async def restore(self):
        for row in self.tasks.queue.unfinished_tasks():
            status = row["status"]
            if row["record"].get("effect_started"):
                restored = self.reconcile(row)
                if restored is None:
                    attempt_id = self.resume_provider(row) if status != "cancelling" else ""
                    if not attempt_id:
                        self.tasks.queue.restore_task(row["id"], "review_required", "结果待核对，请确认后再提交")
                        continue
                    row["resume_attempt"] = attempt_id
                else:
                    row["record"].update(status="succeeded", message="已恢复保存结果", result=restored,
                                         percent=100, progress=100)
                    self.tasks.queue.save_task(row["record"])
                    continue
            if status == "cancelling":
                self.tasks.queue.restore_task(row["id"], "cancelled", "已取消")
                continue
            try:
                await self.handlers[row["type"]](row["request"]["args"], row)
            except Exception:
                log.exception("Could not restore queued task %s", row["id"])
                self.tasks.queue.restore_task(row["id"], "waiting_confirmation", "任务输入无法恢复，请核对后重试")

    async def retry(self, task_id):
        row = self.tasks.queue.task(task_id)
        if row is None:
            return None
        partial = row["status"] == "succeeded" and (row["record"].get("result") or {}).get("errors")
        if not partial and row["status"] not in {"failed", "waiting_confirmation", "review_required", "interrupted"}:
            return None
        return await self.handlers[row["type"]](row["request"]["args"])
