"""Conservative copy preflight for the automatic production pipeline."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher

from .paragraph_storyboard import preserve_paragraph_budget
from .core import digest
from .copy_rewrite import copy_is_locked
from .providers import API


PREFLIGHT_SYSTEM = """你是短视频爆款文案的保守合规编辑。你的任务不是重写文章，而是只修改会明显增加后续生图、发布或合规失败概率的少量表达。

只检查这些范围：暴力血腥和伤害细节、政治人物和政治符号、真实公众人物肖像、品牌商标和平台名称、色情及未成年人高风险内容、医疗金融夸张承诺、广告诱导表达、难以视觉化的抽象描述、过长文案和明显格式问题。还必须按“每一个短句会被单独提交给配音平台”逐句检查：侮辱性比喻、攻击性标签、直白伤害或死亡描述、威胁性引语、引号不成对等内容要改成事实性、中性口播表达。

强制原则：
1. 保留原文开头钩子、核心观点、情绪张力、叙事顺序、金句、成交节奏和结尾行动方向。
2. 没有明确风险的句子原样保留，禁止润色，禁止扩写，禁止大幅缩写。
3. 不改人名、数字、事实和引用；拿不准时只标记风险，不修改。
4. 图片风险优先给出中性视觉建议；除非旁白本身存在明显合规风险，否则不要改旁白。
5. 修改后的全文与原文应高度相似，只做必要的词组或短句替换。
6. 不得声称能够绕过平台审核。

同时从修改后的全文生成顶部两行钩子标题、可可靠识别的人物名称和一句简短免责声明。标题要保持原文冲突与吸引力，不使用夸张承诺。

只返回一个 JSON 对象，不要 Markdown：
{"risk_level":"none|low|medium|high","summary":"简短结论","changes":[{"category":"风险类别","original":"原表达","replacement":"替换表达","reason":"原因"}],"visual_notes":["只用于画面的中性表达建议"],"revised_text":"最小修改后的完整文案","hook_title":"第一行\\n第二行","person_name":"无法可靠识别时为空","disclaimer":"简短免责声明"}
"""


def preflight_current(project) -> bool:
    return bool(
        project.working_text.strip()
        and project.preflight_output_hash == digest(project.working_text)
        and project.preflight_report
    )


def preflight_required(project) -> bool:
    """Automatically preflight only a new, not-yet-storyboarded project."""
    # A later rewrite intentionally changes ``working_text``.  The persisted
    # report is the durable stage checkpoint; do not charge for preflight again
    # when a crash occurs between rewrite and storyboard creation.
    completed = bool(project.preflight_input_hash and project.preflight_report)
    return bool(project.working_text.strip() and not project.shots and not completed)


def _json_object(raw: str) -> dict:
    value = str(raw or "").strip()
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*|\s*```$", "", value, flags=re.I)
    start, end = value.find("{"), value.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("预审结果不是 JSON 对象")
    result = json.loads(value[start:end + 1])
    if not isinstance(result, dict):
        raise ValueError("预审结果格式无效")
    return result


def parse_preflight(raw: str, source: str) -> tuple[str, dict]:
    result = _json_object(raw)
    revised = str(result.get("revised_text") or "").strip()
    if not revised:
        revised = source
    similarity = SequenceMatcher(None, source, revised).ratio()
    ratio = len(revised) / max(1, len(source))
    source_numbers = re.findall(r"\d+(?:\.\d+)?", source)
    revised_numbers = re.findall(r"\d+(?:\.\d+)?", revised)
    guarded = similarity < 0.88 or not 0.9 <= ratio <= 1.1 or source_numbers != revised_numbers
    if guarded:
        revised = source
        result["summary"] = "模型建议改动幅度过大或改变了数字，已保留原文；风险建议仍供查看。"
        result["guarded_original"] = True
    result["similarity"] = round(SequenceMatcher(None, source, revised).ratio(), 4)
    result["input_chars"] = len(source)
    result["output_chars"] = len(revised)
    result["changes"] = result.get("changes") if isinstance(result.get("changes"), list) else []
    result["visual_notes"] = result.get("visual_notes") if isinstance(result.get("visual_notes"), list) else []
    return revised, result


async def run_minimal_preflight(
    project, store, llm_config, token, progress, *, api_factory=API, structured_call=None
):
    if project.preflight_input_hash and project.preflight_report:
        progress("自动制作 · 文案预审已完成，正在复用保存结果")
        return project
    if project.shots:
        progress("自动制作 · 已有分镜项目保持原文，不自动追加预审请求")
        return project
    source = project.working_text.strip()
    if not source:
        raise ValueError("项目文案为空，不能进行文案预审")
    if not project.original_text.strip():
        project.original_text = source
    progress("自动制作 · 正在进行保守文案预审，只处理明确风险表达")
    api = api_factory(store, llm_config, token, progress)
    scope = project.id + "/copy-preflight"
    if structured_call is None:
        raw = await api.llm(PREFLIGHT_SYSTEM, source, scope)
    else:
        raw = await structured_call(api, llm_config, PREFLIGHT_SYSTEM, source, scope, None)
    try:
        revised, report = parse_preflight(raw, source)
    except (ValueError, json.JSONDecodeError) as error:
        revised = source
        report = {
            "risk_level": "unknown",
            "summary": "预审返回格式不完整，已安全保留原文。",
            "changes": [],
            "visual_notes": [],
            "guarded_original": True,
            "parse_error": str(error),
        }
    if copy_is_locked(project):
        revised = project.working_text
        report.update(guarded_original=True, copy_preserved_by_user=True,
                      summary="已按你的选择保留确认文案；预审建议仅供查看，不自动修改正文。")
    project.preflight_input_hash = digest(source)
    preserve_paragraph_budget(project, project.working_text, revised)
    project.working_text = revised
    project.preflight_output_hash = digest(revised)
    project.preflight_report = report
    hook_lines = [line.strip() for line in str(report.get("hook_title") or "").splitlines() if line.strip()]
    if len(hook_lines) == 2:
        project.hook_title = "\n".join(hook_lines)
        project.person_name = str(report.get("person_name") or "").strip()
        project.disclaimer_text = str(report.get("disclaimer") or project.disclaimer_text).strip()
        project.title_source_hash = digest(revised)
    project.touch()
    store.save(project)
    changes = len(report.get("changes", []))
    progress(f"自动制作 · 文案改写与标题完成 · 建议修改 {changes} 处 · 原文已永久保留")
    return project
