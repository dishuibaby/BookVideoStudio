"""Deep-copy rewrite state shared by guided and automatic production."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from difflib import SequenceMatcher

from .paragraph_storyboard import preserve_paragraph_budget
from .core import digest
from .providers import API


class RewriteLengthError(ValueError):
    """The provider returned usable text that is unsafe to adopt automatically."""

    def __init__(self, source_chars: int, output_chars: int, ratio: float):
        super().__init__(
            f"AI 改写字数不符合 ±20% 要求（原文 {source_chars} 字，"
            f"结果 {output_chars} 字）；需人工确认后才能继续制作"
        )
        self.source_chars = source_chars
        self.output_chars = output_chars
        self.ratio = ratio


class RewriteReviewRequired(RuntimeError):
    """All paid rewrite candidates were rejected; no production may follow."""


REWRITE_REVIEW_MODES = frozenset({
    "rewrite_review_required", "rewrite_all_candidates_rejected_fallback",
})
ACCEPTED_REWRITE_MODES = frozenset({
    "deep_rewrite", "deep_rewrite_best_of_3",
    "rewrite_user_selected_candidate", "rewrite_user_approved_original",
    "rewrite_user_edited", "manual_review",
})


def rewrite_review_required(project) -> bool:
    return (project.auto_rewrite and not project.shots
            and project.rewrite_report.get("mode") in REWRITE_REVIEW_MODES)


def rewrite_current(project) -> bool:
    return bool(
        project.working_text.strip()
        and project.rewrite_output_hash == digest(project.working_text)
        and project.rewrite_report.get("mode") in ACCEPTED_REWRITE_MODES
    )


def rewrite_required(project) -> bool:
    """Rewrite a fresh project once, unless the user explicitly opted out."""
    return bool(
        project.auto_rewrite and project.working_text.strip()
        and not project.shots and not rewrite_current(project)
    )


def extract_rewritten_text(raw: str, source: str) -> tuple[str, dict]:
    """Extract a pure final copy and enforce the existing prompt's ±20%."""
    value = str(raw or "").strip()
    blocks = re.findall(r"```(?:[^\n`]*)\n([\s\S]*?)```", value)
    result = blocks[-1].strip() if blocks else value
    result = re.sub(r"^(?:最终文案|改写后文案|正文)\s*[:：]\s*", "", result).strip()
    if not result:
        raise ValueError("AI 改写没有返回最终文案；原文已保留，请重试")
    ratio = len(result) / max(1, len(source.strip()))
    if not 0.8 <= ratio <= 1.2:
        raise RewriteLengthError(len(source.strip()), len(result), ratio)
    return result, {
        "mode": "deep_rewrite",
        "input_chars": len(source.strip()),
        "output_chars": len(result),
        "length_ratio": round(ratio, 4),
    }


async def run_deep_rewrite(project, store, prompts, llm_config, token, progress,
                           *, api_factory=API):
    if rewrite_review_required(project):
        raise RewriteReviewRequired("三轮改写候选均未通过校验；请在制作队列核对文案并明确选择后继续")
    if not rewrite_required(project):
        if rewrite_current(project):
            progress("自动制作 · 已复用保存的深度改写结果，不重复收费")
        elif not project.auto_rewrite:
            progress("自动制作 · 已按你的选择保留原文，不调用改写")
        return project
    source = project.working_text.strip()
    if not project.original_text.strip():
        project.original_text = source
    progress("自动制作 · 正在进行 3 轮文案改写、逐轮自评并择优")
    api = api_factory(store, llm_config, token, progress)
    system = prompts.role(project.category, "rewrite")
    resumable = (
        project.rewrite_input_hash == digest(source)
        and project.rewrite_report.get("mode") == "deep_rewrite_in_progress"
    )
    rounds = list(project.rewrite_report.get("rounds", [])) if resumable else []
    candidates = []
    for item in rounds:
        if item.get("valid") and item.get("output"):
            candidates.append((float(item["score"]), -int(item["round"]), item["output"], item))
    project.rewrite_input_hash = digest(source)
    for round_no in range(1, 4):
        if any(int(item.get("round", 0)) == round_no for item in rounds):
            progress(f"自动制作 · 已恢复文案改写第 {round_no}/3 轮结果，不重复调用")
            continue
        if hasattr(token, "check"):
            token.check()
        round_system = (
            system
            + f"\n\n这是候选改写第 {round_no}/3 轮。严禁使用无意义的、装饰性的状语和补语（如“缓缓地”“轻轻地”“深深地”“不由自主地”等空洞修饰），用干净准确的动词和事实表达；请在内部从开头吸引力、口语自然度、"
              "信息完整度和字数约束四项自评并修正；最终仍只输出正文，不输出评分。"
        )
        raw = await api.llm(
            round_system, source,
            project.id + "/deep-rewrite/" + digest(source)[:16] + f"/round-{round_no}",
        )
        try:
            candidate, parsed = extract_rewritten_text(raw, source)
            similarity = SequenceMatcher(None, source, candidate).ratio()
            # Deterministic local scoring keeps selection auditable and avoids
            # a fourth paid "judge" request. Diversity is rewarded modestly;
            # valid length and preservation remain hard gates above.
            score = round(100 - abs(1 - parsed["length_ratio"]) * 40
                          + (1 - similarity) * 10, 3)
            item = {**parsed, "round": round_no, "valid": True,
                    "score": score, "similarity": round(similarity, 4),
                    "output": candidate}
            candidates.append((score, -round_no, candidate, item))
        except Exception as error:
            item = {"round": round_no, "valid": False, "error": str(error),
                    "input_chars": len(source), "output_chars": len(str(raw or "").strip()),
                    "output": str(raw or "").strip()}
        rounds.append(item)
        project.rewrite_report = {"mode": "deep_rewrite_in_progress", "rounds": rounds}
        project.touch(); store.save(project)
        progress(f"自动制作 · 文案改写第 {round_no}/3 轮已完成并保存")

    if candidates:
        _, _, revised, selected = max(candidates)
        report = {"mode": "deep_rewrite_best_of_3", "rounds": rounds,
                  "selected_round": selected["round"],
                  "input_chars": len(source), "output_chars": len(revised),
                  "length_ratio": selected["length_ratio"]}
    else:
        report = {"mode": "rewrite_review_required", "rounds": rounds,
                  "input_chars": len(source), "output_chars": len(source),
                  "source_text": source,
                  "warning": "三轮候选均未通过校验，等待用户确认文案"}
        project.rewrite_report = report
        project.rewrite_output_hash = ""
        project.touch();store.save(project)
        progress("自动制作 · 三轮改写候选均不合格，已暂停等待你确认文案")
        raise RewriteReviewRequired("三轮改写候选均未通过校验；请在制作队列核对文案并明确选择后继续")
    preserve_paragraph_budget(project, project.working_text, revised)
    project.working_text = revised
    project.rewrite_input_hash = digest(source)
    project.rewrite_output_hash = digest(revised)
    project.rewrite_report = report
    project.touch();store.save(project)
    progress("自动制作 · 三轮改写已择优完成，原始文案和逐轮结果均已保存")
    return project


def resolve_rewrite_review(project, *, round_no: int | None, text: str) -> None:
    """Record an explicit user decision using only already-saved candidates."""
    if not rewrite_review_required(project):
        raise ValueError("项目当前没有待确认的改写结果")
    report = project.rewrite_report
    source = str(report.get("source_text") or project.working_text).strip()
    if digest(source) != project.rewrite_input_hash:
        raise ValueError("待确认文案与原改写请求不一致，不能直接采用")
    chosen = str(text or "").strip()
    if not chosen:
        raise ValueError("确认后的文案不能为空")
    if round_no is None:
        if chosen != source:
            raise ValueError("选择保留原文时，文案必须与待改写文案一致")
        mode = "rewrite_user_approved_original"
    elif round_no == 0:
        if chosen == source:
            raise ValueError("手动修订稿与待改写文案相同；如需原文请明确选择保留原文")
        mode = "rewrite_user_edited"
    else:
        item = next((item for item in report.get("rounds", [])
                     if int(item.get("round", 0)) == round_no), None)
        if item is None or not str(item.get("output") or "").strip():
            raise ValueError("该轮候选稿没有保存在本机，不能采用")
        mode = "rewrite_user_selected_candidate"
    preserve_paragraph_budget(project, project.working_text, chosen)
    project.working_text = chosen
    project.rewrite_output_hash = digest(chosen)
    project.rewrite_report = {
        **report, "mode": mode, "selected_round": round_no,
        "user_confirmed_at": datetime.now(timezone.utc).isoformat(),
        "user_edited": round_no == 0 or (
            round_no is not None and chosen != item["output"].strip()),
        "output_chars": len(chosen),
    }
    project.touch()


def copy_is_locked(project):
    """An explicit preserve choice or a still-current manually adopted copy."""
    return not project.auto_rewrite or (rewrite_current(project) and
                                       project.rewrite_report.get("mode") == "manual_review")
