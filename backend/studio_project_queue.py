"""Advance project plans through the same submission routes used by manual tasks."""

from __future__ import annotations

import asyncio
import logging
from uuid import uuid4

from studio_queue import _stamp, plan_step

log = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "cancelling"}
HELD = {"waiting_confirmation", "review_required"}


class ProjectQueue:
    def __init__(self, tasks, inspect, submit, limit=2):
        self.tasks = tasks
        self.inspect = inspect
        self.submit = submit
        self.limit = limit
        self._wake = None

    def notify(self):
        if self._wake is not None:
            self._wake.set()

    def create(self, project_id, mode, regenerate_stale, signature=None):
        if existing := self.tasks.queue.active_plan(project_id):
            return existing
        current = self.inspect(project_id, mode, validate=True)
        if signature and signature != current["signature"]:
            raise ValueError("项目设置已变化，请重新查看入队预览")
        if current["stale"] and not regenerate_stale:
            raise ValueError("请先确认重新生成过期素材，或在分镜中确认沿用")
        stamp = _stamp()
        plan = self.tasks.queue.submit_plan({
            "id": uuid4().hex, "project_id": project_id, "title": current["title"],
            "mode": mode, "signature": current["signature"], "prompts": current["prompts"],
            "jobs": {}, "history": [], "created": stamp, "updated": stamp,
            "status": "queued", "phase": "prepare", "message": "等待开始", "progress": current["progress"],
        })
        self.notify()
        return plan

    def control(self, plan, action, *, confirm_unknown=False, regenerate_stale=False):
        current = self._results(plan)
        if action in {"pause", "cancel"}:
            if plan["status"] in {"succeeded", "cancelled"}:
                raise ValueError("此项目已结束")
            status = "paused" if action == "pause" else "cancelled"
            self._set(plan, status, "已暂停，正在执行的任务会处理到安全点" if action == "pause" else "已取消后续步骤")
            for row in current.values():
                if (row and row["status"] == "queued" and row.get("plan_owner") == plan["id"]
                        and not row.get("manual_interest")):
                    self.tasks.cancel(row["id"])
            return plan
        if action != "resume" or plan["status"] not in {"paused", "failed", "waiting_confirmation", "review_required"}:
            raise ValueError("此项目当前无法继续")
        if any(row and row["status"] in ACTIVE for row in current.values()):
            raise ValueError("请等正在执行的任务结束后继续")
        if (plan["status"] == "review_required" or any(row and row["status"] == "review_required" for row in current.values())) and not confirm_unknown:
            raise ValueError("请先核对服务商结果，确认后重试")
        refreshed = self.inspect(plan["project_id"], plan["mode"], validate=True)
        changed = plan["signature"] != refreshed["signature"] or self._prompt_changed(plan, refreshed)
        if changed and refreshed["stale"] and not regenerate_stale:
            raise ValueError("项目内容已变化，请确认重新生成过期素材")
        plan["signature"] = refreshed["signature"]
        plan["prompts"] = refreshed["prompts"]
        plan["progress"] = refreshed["progress"]
        for key, row in current.items():
            if changed or not row or row["status"] != "succeeded" or row.get("unadopted") or (row.get("result") or {}).get("retained"):
                plan["history"].append(plan["jobs"].pop(key))
        self._set(plan, "queued", "等待继续")
        return plan

    def _set(self, plan, status, message):
        plan.update(status=status, message=message)
        self.tasks.queue.save_plan(plan)
        if status != "running":
            self.notify()

    def _results(self, plan):
        return {key: self.tasks.get(job["id"]) for key, job in plan["jobs"].items()}

    def _prompt_changed(self, plan, current):
        return any(prompt and current["prompts"].get(key) != prompt for key, prompt in plan["prompts"].items())

    async def _launch(self, plan, key, kind, payload):
        context = plan_step.set((plan["id"], key))
        try:
            receipt = await self.submit(kind, plan["project_id"], payload)
        finally:
            plan_step.reset(context)
        plan["jobs"][key] = {"id": receipt["task_id"], "step": key, "type": kind}
        self.tasks.queue.save_plan(plan)

    async def _advance(self, plan):
        current = await asyncio.to_thread(self.inspect, plan["project_id"], plan["mode"])
        latest = self.tasks.queue.plan(plan["id"])
        if latest is None or latest["updated"] != plan["updated"]:
            return
        plan["progress"] = current["progress"]
        if current["signature"] != plan["signature"] or self._prompt_changed(plan, current):
            self._set(plan, "waiting_confirmation", "项目内容或生成设置已变化，请核对后继续")
            return
        if plan["status"] == "queued":
            self._set(plan, "running", "正在检查素材")
        jobs = self._results(plan)
        wait_for_active = False
        for key, job in jobs.items():
            if job is None:
                self._set(plan, "waiting_confirmation", "缺少任务记录，请核对后继续")
                return
            state = job["status"]
            if state in ACTIVE:
                wait_for_active = True
                continue
            if state in HELD or job.get("unadopted") or (job.get("result") or {}).get("retained"):
                self._set(plan, "review_required" if state == "review_required" else "waiting_confirmation",
                          job.get("message") or "有素材等待确认")
                return
            if state in {"failed", "cancelled", "interrupted"}:
                # A manually applied result can satisfy the step after a failed attempt.
                kind, _, shot = key.partition(":")
                if not shot or shot in current.get(kind, []):
                    self._set(plan, "failed", job.get("message") or "部分任务未完成")
                    return

        missing_prompts = current["missing_prompts"]
        if missing_prompts:
            plan["phase"] = "prompts"
            if "prompts" not in jobs:
                await self._launch(plan, "prompts", "prompts", {})
            elif not wait_for_active:
                self._set(plan, "failed", "还有待补的画面提示词")
            return
        if any(not value for value in plan["prompts"].values()):
            plan["prompts"] = current["prompts"]
        plan["phase"] = "materials"
        for kind in ("images", "tts"):
            if any(key.startswith(kind + ":") and job["status"] in ACTIVE for key, job in jobs.items()):
                continue
            if current[kind]:
                shot = current[kind][0]
                key = f"{kind}:{shot}"
                if key in jobs:
                    self._set(plan, "waiting_confirmation", "生成结果需要核对，请检查对应分镜")
                    return
                await self._launch(plan, key, kind, {"shot_ref": shot, "only_missing": True})
                wait_for_active = True
        if wait_for_active:
            self._set(plan, "running", "正在处理素材")
            return
        if plan["mode"] == "export":
            plan["phase"] = "export"
            if "export" not in jobs:
                await self._launch(plan, "export", "export", {"only_missing": True})
                return
            elif jobs["export"]["status"] == "succeeded":
                plan["export_path"] = (jobs["export"].get("result") or {}).get("export_path", "")
            if not plan.get("export_path"):
                self._set(plan, "failed", "剪映草稿未写入")
                return
        plan["phase"] = "done"
        self._set(plan, "succeeded", "已完成")

    async def run(self, paused):
        self._wake = asyncio.Event()
        while True:
            self._wake.clear()
            if not paused():
                eligible = [p for p in self.tasks.queue.plans(active=True) if p["status"] in {"queued", "running"}]
                eligible.sort(key=lambda p: p["status"] != "running")
                for plan in eligible[:self.limit]:
                    try:
                        await self._advance(plan)
                    except asyncio.CancelledError:
                        raise
                    except (ValueError, OSError) as error:
                        self._set(plan, "waiting_confirmation", str(error))
                    except Exception as error:
                        log.exception("Could not advance project %s", plan["id"])
                        detail = getattr(error, "detail", "") or str(error)
                        self._set(plan, "failed", detail or "项目处理失败")
            try:
                async with asyncio.timeout(.3):
                    await self._wake.wait()
            except TimeoutError:
                pass
