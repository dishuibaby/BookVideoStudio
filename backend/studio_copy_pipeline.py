"""Pure-domain copy cleaning, multi-round rewrite prompting, and local overlap analysis."""
from __future__ import annotations

from difflib import SequenceMatcher
import json
import re
from typing import Any, Iterable

BUILTIN_STORYTELLER_PROMPT_ID = "builtin_storyteller_v52"

CLEAN_SOURCE_SYSTEM = """你是一名资深的自媒体短视频创作专家，擅长文案的结构化梳理与语言优化。

请对我提供的原始口播逐字稿进行整理加工，严格遵守以下要求：
1. 按主题逻辑分段：根据观点递进和话题转换，将文案切分为多个自然段落；段落之间要有清晰的逻辑层次和节奏感，让听众能跟上思路。
2. 修正错别字与语序：全面排查并修正同音错别字、ASR 识别错误、病句、语序不通顺的地方；提升语句规范性，同时确保朗读时流畅自然，适合口播。
3. 保留原文内容与风格：只做分段和语句梳理，不删减任何核心事实或观点，不添加新观点或虚构信息；保持原作者的表达风格和语气，不替换成你自己的风格。
4. 区分“搬运残留”与“分集结构”：如果开头或末尾存在原作者的固定账号名、外链或求赞求关注引导，做干净清理；但若原文属于上下集分篇，需保留末尾“留悬念+预告下集”的收束结构，不要误删。
5. 只输出整理后的完整纯文本正文，不要输出任何解释、标题或 Markdown 代码块标记。"""

BLUEPRINT_EXTRACT_SYSTEM = """你是短视频爆款文案结构分析师。请从用户提供的对标口播文案中，提取“爆款叙事骨架 + 硬事实账本 + 原句表达黑名单”，只返回一个合法 JSON 对象，不要输出任何额外解释或 Markdown。

要求：
1. 识别原文题材类型（盘点排名 / 单人故事 / 多人多事件 / 人文地理 / 健康科普 / 通用），锁定全部案例、名次、出场顺序、关键因果和悬念揭晓位置。
2. 提取黄金 3 秒钩子的“机制”（例如：反常识、数字反差、命运冲突、痛点提问、悬念留白）及核心事实，但不要把原句当作唯一写法。
3. 提取必须保留的硬事实（人物、地点、年代、数字、书名、关键因果），绝不遗漏或虚构。
4. 提取“banned_phrases”（原文中 8-20 个高辨识度的独创短语、比喻、句式或标志性转场词），后续创作时必须避开这些原句表达。

严格返回如下 JSON 结构：
{
  "content_type": "盘点排名|单人故事|多人多事件|人文地理|健康科普|通用",
  "structure_beats": [
    {
      "index": 1,
      "role": "钩子|铺垫|案例|转折|高潮|收束",
      "summary": "本段要讲的核心内容与推进作用",
      "key_facts": ["必须保留的事实/人物/数字"],
      "emotion": "好奇|惊叹|惋惜|共鸣|敬重|悬念"
    }
  ],
  "hook_mechanism": "反常识|数字反差|命运冲突|痛点共鸣|悬念提问",
  "hook_core_fact": "开头钩子依赖的核心事实或反差",
  "must_keep_facts": ["人物/地点/年代/数字/书名/核心因果"],
  "golden_points": ["核心观点或金句要表达的语义（用概括句，不要照抄原句）"],
  "banned_phrases": ["原文高辨识度短语1", "原文高辨识度短语2"],
  "ending_function": "排名讨论|人物感悟|悬念预告|自然收束"
}"""

STORYTELLER_V52_PERSONA = """你是资深微信视频号图书带货口播文案操盘手，固定叙述人设：华夏山河说书人。
- 基本身份：热爱中国历史、山川地理与传统文化的民间文化讲述者，像见多识广、爱讲故事的中年老哥哥，不居高临下说教，不虚构亲历、实地考察或特殊身份。
- 语言风格：沉稳大气的北方白话 + 传统说书人的悬念感 + 国家地理纪录片式的画面感。自然称观众为“您”，短句为主、长短交错，适合真人或 AI 配音。
- 画面表达：拒绝“风景优美、历史悠久”等空泛形容词，优先用有依据的空间尺度、自然景观、人物动作、建筑结构、时间跨度和视觉反差营造镜头感。
- 情绪与态度：对历史与山河保持尊重，不神化人物，不强行上升大道理，不制造衰老焦虑。"""

BASE_REWRITE_GUARDRAILS = """【强制创作底座】
1. 原文结构与盘点序号锁定：严格保留原文的叙事类型、案例数量、名次、出场顺序、关键因果与悬念揭晓位置；盘点类每个节点开头必须明确报出名次（如“第十名”“第九位”），绝不漏报序号；同一原理或用途只讲透一次，严禁车轱辘话重复解释。
2. 黄金 3 秒短句抛钩：第一句严格控制在 25 字以内，必须用直接设问或强反差结论开场（保留原文钩子机制但严禁照抄原文第一段）；严禁“把时钟往回拨 / 几百年前 / 说到某某”这类缓慢背景铺垫起手。
3. 口播“一问一答”呼吸感：每段至少安排 1 处短促互动、设问或反转停顿（如“您猜怎么着？”“错！”“多少口？”），单句尽量不超过 22 字，严禁连续 3 句以上纯陈述长句写成散文或书面报告腔。
4. 脱稿重写原则：严禁逐句换同义词或沿用原文句式顺序，必须脱离原句重新组织语言；除专有名词、书名、必要引文外，尽量避免出现连续 5 个及以上与原文相同的汉字。
5. 保留分集预告功能：清理的是原账号固定名称与无关外链；若原文为上下集分篇结构，结尾必须保留“留悬念 + 引导看下集”的追更转化功能（重写具体话术，不要一刀切删光）。
6. 事实审慎：不改变历史人物、地点、年代和关键数字，不编造对话、专家、临床数据或未核实卖点。
7. 去 AI 味与口播规范：禁止出现“在这个快节奏的时代”“让我们一起”“殊不知”“值得一提的是”“不禁让人”“可谓是”“由此可见”“瞬间破防”“颠覆认知”等套路表达；删掉空洞的 AI 腔万能修饰语（如“缓缓地”“轻轻地”“深深地”“静静地”“默默地”“不由自主地”“下意识地”“眼里闪过一丝”“嘴角泛起一抹”等无画面信息的套词），同时保留有真实动作力度和生活触感的具体白话描写，不要把故事写干瘪；禁止输出剧本标注（如[画面：...]）、Markdown 符号（#、**、-）或任何分析说明，只输出纯口播正文。
8. 彻底去营销化：禁止出现“小黄车”“购物车”“橱窗”“点击链接”“下单”“购买”“拍一本”“赶紧入手”“感兴趣的朋友可以看看”“值得您入手”“建议家家户户备一本”等直接或变相引导购买话术。"""

INTENSITY_GUIDANCE = {
    "standard": (
        "【改写强度：标准（目标差异度 ~40%+）】\n"
        "- 严格对标原文信息流节奏，只换表达血肉、不换骨架；重写开头切入语、转场句和画面细节描述。"
    ),
    "deep": (
        "【改写强度：深度脱稿（目标差异度 ~65%+）】\n"
        "- 脱离原文句序，按节点事实账本从零重建段落主语、起笔方式、比喻意象与衔接逻辑，确保句式结构与原文明显不同。"
    ),
    "high": (
        "【改写强度：高度原创（目标差异度 ~80%+）】\n"
        "- 彻底打碎原文语言壳子，只保留叙事功能块、事实账本与核心悬念位置，全部采用全新的口语叙事角度、画面感动作描写与自然转场。"
    ),
}

AI_CLICHE_PHRASES = (
    "在这个快节奏的时代",
    "让我们一起",
    "殊不知",
    "值得一提的是",
    "不禁让人",
    "令人唏嘘",
    "可谓是",
    "堪称",
    "娓娓道来",
    "由此可见",
    "综上所述",
    "不得不说",
    "瞬间破防",
    "颠覆认知",
    "愿我们都能",
    "不由自主地",
    "下意识地",
    "眼里闪过一丝",
    "嘴角泛起一抹",
    "心里五味杂陈",
)

MARKETING_BAN_PHRASES = (
    "小黄车",
    "购物车",
    "橱窗",
    "点击链接",
    "下单",
    "赶紧入手",
    "拍一本",
    "值得您入手",
    "感兴趣的朋友可以看看",
    "喜欢的朋友别错过",
    "想了解更多就去看看",
    "建议家家户户备一本",
)


def extract_clean_copy_text(raw: str) -> str:
    """Extract pure spoken script text, stripping optional code fences and prefixes."""
    value = str(raw or "").strip()
    blocks = re.findall(r"```(?:[^\n`]*)\n([\s\S]*?)```", value)
    result = blocks[-1].strip() if blocks else value
    result = re.sub(
        r"^(?:最终文案|改写后文案|二创文案|整理后文案|正文)\s*[:：]\s*",
        "",
        result,
    ).strip()
    return result


def parse_blueprint_json(raw: str) -> dict[str, Any] | None:
    """Parse structured blueprint JSON from LLM output safely."""
    value = str(raw or "").strip()
    if not value:
        return None
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*|\s*```$", "", value, flags=re.I).strip()
    start = value.find("{")
    end = value.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        parsed = json.loads(value[start : end + 1])
    except (ValueError, TypeError):
        return None
    if not isinstance(parsed, dict):
        return None
    if not parsed.get("structure_beats") and not parsed.get("must_keep_facts"):
        return None
    return parsed


def summarize_blueprint(blueprint: dict[str, Any] | None) -> dict[str, Any]:
    """Return compact UI-friendly summary of the extracted narrative blueprint."""
    if not isinstance(blueprint, dict):
        return {}
    beats = blueprint.get("structure_beats") or []
    return {
        "content_type": str(blueprint.get("content_type") or ""),
        "hook_mechanism": str(blueprint.get("hook_mechanism") or ""),
        "ending_function": str(blueprint.get("ending_function") or ""),
        "beat_count": len(beats) if isinstance(beats, list) else 0,
        "fact_count": len(blueprint.get("must_keep_facts") or []),
        "banned_count": len(blueprint.get("banned_phrases") or []),
    }


def _normalize_with_mapping(text: str) -> tuple[str, list[int]]:
    """Keep CJK/ASCII alphanumerics and map normalized index -> original char index."""
    norm_chars: list[str] = []
    index_map: list[int] = []
    for idx, ch in enumerate(text):
        if "\u4e00" <= ch <= "\u9fff" or ch.isalnum():
            norm_chars.append(ch.lower())
            index_map.append(idx)
    return "".join(norm_chars), index_map


def _is_protected_span(span_norm: str, protected_norms: set[str], min_run_chars: int = 5) -> bool:
    if not span_norm:
        return True
    if span_norm.isdigit():
        return True
    stripped = span_norm
    for term in sorted(protected_norms, key=len, reverse=True):
        if term and term in stripped:
            stripped = stripped.replace(term, "")
    if not stripped or (stripped != span_norm and len(stripped) < min_run_chars):
        return True
    return False


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def analyze_copy_overlap(
    source_text: str,
    candidate_text: str,
    *,
    protected_terms: Iterable[str] = (),
    min_run_chars: int = 5,
) -> dict[str, Any]:
    """Compute local overlap metrics, contiguous matching spans, and hygiene flags."""
    src = str(source_text or "").strip()
    cand = str(candidate_text or "").strip()
    if not src or not cand:
        return {
            "estimated_overlap_pct": 0.0,
            "sequence_similarity_pct": 0.0,
            "source_chars": len(src),
            "candidate_chars": len(cand),
            "length_ratio": 0.0,
            "overlap_spans": [],
            "flagged_phrases": [],
            "paragraph_overlaps": [],
            "ai_cliches": [],
            "marketing_hits": [],
        }

    protected_norms: set[str] = set()
    for term in protected_terms:
        norm_term, _ = _normalize_with_mapping(str(term or ""))
        if len(norm_term) >= 2:
            protected_norms.add(norm_term)
    for book_match in re.findall(r"《([^》]+)》", src + "\n" + cand):
        norm_book, _ = _normalize_with_mapping(book_match)
        if len(norm_book) >= 2:
            protected_norms.add(norm_book)

    src_norm, _ = _normalize_with_mapping(src)
    cand_norm, cand_map = _normalize_with_mapping(cand)

    # 1. Contiguous matching spans (>= min_run_chars) via SequenceMatcher blocks
    matcher = SequenceMatcher(None, src_norm, cand_norm, autojunk=False)
    raw_intervals: list[tuple[int, int]] = []
    for block in matcher.get_matching_blocks():
        if block.size < min_run_chars:
            continue
        span_norm = cand_norm[block.b : block.b + block.size]
        if _is_protected_span(span_norm, protected_norms, min_run_chars):
            continue
        orig_start = cand_map[block.b]
        orig_end = cand_map[block.b + block.size - 1] + 1
        raw_intervals.append((orig_start, orig_end))

    # Also catch repeated substrings that SequenceMatcher may skip when reordered
    window = max(5, min_run_chars)
    if len(cand_norm) >= window and len(src_norm) >= window:
        src_substrings = {src_norm[i : i + window] for i in range(len(src_norm) - window + 1)}
        i = 0
        while i <= len(cand_norm) - window:
            gram = cand_norm[i : i + window]
            if gram in src_substrings:
                j = i + window
                while j < len(cand_norm) and cand_norm[i : j + 1] in src_norm:
                    j += 1
                span_norm = cand_norm[i:j]
                if not _is_protected_span(span_norm, protected_norms, min_run_chars):
                    raw_intervals.append((cand_map[i], cand_map[j - 1] + 1))
                i = j
            else:
                i += 1

    merged_intervals = _merge_intervals(raw_intervals)
    overlap_spans = [
        {
            "start": start,
            "end": end,
            "text": cand[start:end],
            "length": len(cand[start:end]),
        }
        for start, end in merged_intervals
        if cand[start:end].strip()
    ]
    flagged_phrases = list(dict.fromkeys(item["text"] for item in overlap_spans))

    # 2. 4-gram overlap percentage (closer to plagiarism detectors than full-text diff)
    gram_n = 4
    src_grams = {src_norm[i : i + gram_n] for i in range(len(src_norm) - gram_n + 1)}
    if len(cand_norm) >= gram_n and src_grams:
        cand_grams = [cand_norm[i : i + gram_n] for i in range(len(cand_norm) - gram_n + 1)]
        matched_grams = sum(1 for g in cand_grams if g in src_grams and not _is_protected_span(g, protected_norms, gram_n))
        gram_overlap_pct = round(matched_grams / max(1, len(cand_grams)) * 100.0, 1)
    else:
        gram_overlap_pct = 0.0

    # Combine 4-gram overlap and contiguous span coverage
    covered_norm_chars = sum(
        len(_normalize_with_mapping(item["text"])[0]) for item in overlap_spans
    )
    span_coverage_pct = round(covered_norm_chars / max(1, len(cand_norm)) * 100.0, 1)
    estimated_overlap_pct = round(min(100.0, max(gram_overlap_pct, span_coverage_pct)), 1)
    sequence_similarity_pct = round(matcher.ratio() * 100.0, 1)

    # 3. Paragraph-level overlap breakdown
    paragraph_overlaps: list[dict[str, Any]] = []
    paragraphs = [p.strip() for p in re.split(r"\n+", cand) if p.strip()]
    for idx, para in enumerate(paragraphs, 1):
        p_norm, _ = _normalize_with_mapping(para)
        if len(p_norm) >= gram_n and src_grams:
            p_grams = [p_norm[i : i + gram_n] for i in range(len(p_norm) - gram_n + 1)]
            hits = sum(1 for g in p_grams if g in src_grams and not _is_protected_span(g, protected_norms, gram_n))
            p_pct = round(hits / max(1, len(p_grams)) * 100.0, 1)
        else:
            p_pct = 0.0
        paragraph_overlaps.append({
            "index": idx,
            "preview": para[:42] + ("…" if len(para) > 42 else ""),
            "overlap_pct": p_pct,
            "chars": len(para),
        })

    ai_cliches = [phrase for phrase in AI_CLICHE_PHRASES if phrase in cand]
    marketing_hits = [phrase for phrase in MARKETING_BAN_PHRASES if phrase in cand]

    return {
        "estimated_overlap_pct": estimated_overlap_pct,
        "sequence_similarity_pct": sequence_similarity_pct,
        "source_chars": len(src),
        "candidate_chars": len(cand),
        "length_ratio": round(len(cand) / max(1, len(src)), 4),
        "overlap_spans": overlap_spans,
        "flagged_phrases": flagged_phrases,
        "paragraph_overlaps": paragraph_overlaps,
        "ai_cliches": ai_cliches,
        "marketing_hits": marketing_hits,
    }


def _length_band_instruction(target_chars: int) -> str:
    if target_chars <= 0:
        return "【字数要求】保持与原文大致相当（浮动控制在 ±10% 以内）。"
    low = max(50, int(round(target_chars * 0.9)))
    high = max(low + 20, int(round(target_chars * 1.1)))
    return f"【字数要求】目标基准约 {target_chars} 字，成稿严格控制在 {low}–{high} 字（±10% 以内）。"


def _switches_instruction(*, embed_book: bool, opening_like_cta: bool, book_name: str) -> str:
    parts: list[str] = []
    if embed_book:
        if book_name.strip():
            parts.append(
                f"【图书自然植入：开启】本项目图书为《{book_name.strip()}》。"
                "在不破坏原文结构与悬念的前提下，在最自然相关的位置提及书名与可核实的阅读价值，禁止任何直接或变相引导购买。"
            )
        else:
            parts.append("【图书自然植入：开启】仅使用原文或资料中真实存在的书名自然过渡，禁止编造书名和任何引导购买话术。")
    else:
        parts.append("【图书自然植入：关闭】本稿不植入任何图书名称、书籍介绍或商品卖点。")

    if opening_like_cta:
        parts.append(
            "【首段点赞互动：开启】在第一段的内容钩子之后、正式展开正文之前，"
            "用与观众聊天的老友口吻自然插入一句简短的点赞互动语（全文仅此一次，措辞随本期内容自然变化，不要机械照抄模板），然后顺畅进入正文。"
        )
    else:
        parts.append("【首段点赞互动：关闭】不要添加任何点赞、关注、收藏或转发引导语。")
    return "\n".join(parts)


def build_round_system_prompt(
    round_index: int,
    total_rounds: int,
    *,
    base_system: str,
    intensity: str = "deep",
    embed_book: bool = False,
    opening_like_cta: bool = False,
    book_name: str = "",
    target_chars: int = 0,
    blueprint: dict[str, Any] | None = None,
    overlap_report: dict[str, Any] | None = None,
    flags: list[str] | None = None,
) -> str:
    """Assemble per-round system prompt combining base persona, intensity, switches, and feedback."""
    intensity_key = intensity if intensity in INTENSITY_GUIDANCE else "deep"
    sections = [
        base_system.strip(),
        BASE_REWRITE_GUARDRAILS,
        INTENSITY_GUIDANCE[intensity_key],
        _length_band_instruction(target_chars),
        _switches_instruction(embed_book=embed_book, opening_like_cta=opening_like_cta, book_name=book_name),
    ]

    if blueprint and round_index == 1:
        banned = [str(x).strip() for x in (blueprint.get("banned_phrases") or []) if str(x).strip()]
        if banned:
            sections.append("【原句表达黑名单（严禁复用以下原文词组）】\n- " + "\n- ".join(banned[:20]))
        sections.append(
            f"【第 1/{total_rounds} 轮任务：脱稿初稿】\n"
            "你将收到一份结构化的“爆款骨架与硬事实账本”。请完全脱离原作者句式，按节点顺序与黄金 3 秒钩子机制从零组织语言写出完整口播初稿。"
        )
    elif round_index == 1:
        sections.append(
            f"【第 1/{total_rounds} 轮任务：强脱稿初稿】\n"
            "请先在内部拆解原文的段落节奏、事实清单与钩子机制，再完全脱离原句重写，禁止照搬原文开头和句式。"
        )
    elif round_index == 2:
        sections.append(
            f"【第 2/{total_rounds} 轮任务：跨模型换皮与口语节奏重塑】\n"
            "用户消息中是上一轮生成的口播稿以及必须锁定的核心事实。请站在听众（中老年及文化爱好者）的收听体验角度检查并重写：\n"
            "1. 开头第一句必须 ≤ 25 字直抛钩子（反差/设问），砍掉慢热背景铺垫；\n"
            "2. 把长陈述句拆成“短句 + 一问一答/反转停顿”的口播呼吸感，禁止散文报告腔；\n"
            "3. 核对盘点类是否每个节点都报清了名次、有无车轱辘话重复解释；保留所有事实与数字。"
        )
    elif round_index == 3:
        feedback_lines = [
            f"【第 3/{total_rounds} 轮任务：本地预查重降重与节奏终校】",
            "请针对下方本地预查重报告中的重合片段、字数偏差或事实提醒，重构命中重合的段落（保留未命中段落的优质表达），并复核开头 ≤ 25 字抛钩、短句一问一答节奏与名次序号完整，确保整篇可读性与原创度同时达标。",
        ]
        if overlap_report:
            feedback_lines.append(f"- 当前本地预估重合率：{overlap_report.get('estimated_overlap_pct', 0)}%")
            spans = overlap_report.get("flagged_phrases") or []
            if spans:
                feedback_lines.append("- 必须重写的连续重合片段：\n  * " + "\n  * ".join(spans[:15]))
            cliches = overlap_report.get("ai_cliches") or []
            if cliches:
                feedback_lines.append("- 必须删改的 AI 味套话：" + "、".join(cliches))
            marketing = overlap_report.get("marketing_hits") or []
            if marketing:
                feedback_lines.append("- 必须删除的营销禁用词：" + "、".join(marketing))
        if flags:
            feedback_lines.append("- 事实/数字变化提醒（请核对保持准确）：\n  * " + "\n  * ".join(flags[:10]))
        sections.append("\n".join(feedback_lines))
    else:
        feedback_lines = [
            f"【第 {round_index}/{total_rounds} 轮任务：终审收口与口播校验】",
            "请以口播终审编辑的身份通读全稿：检查断句是否顺口、人称与逻辑是否连贯、字数是否落在目标范围内、事实数字是否准确，并消除任何残留的重复表达或 AI 味。",
        ]
        if overlap_report and (overlap_report.get("flagged_phrases") or overlap_report.get("ai_cliches")):
            spans = overlap_report.get("flagged_phrases") or []
            if spans:
                feedback_lines.append("- 仍需顺手改写的重合片段：" + " | ".join(spans[:10]))
        sections.append("\n".join(feedback_lines))

    sections.append("【最终输出格式】只输出完整的口播正文纯文本，不要任何标题、说明、JSON 或代码块。")
    return "\n\n".join(part for part in sections if part)


def build_targeted_revise_prompt(
    base_system: str,
    *,
    flagged_phrases: list[str],
    source_facts: list[str] | None = None,
    book_name: str = "",
    embed_book: bool = False,
    opening_like_cta: bool = False,
    target_chars: int = 0,
) -> str:
    """Build system prompt for localized rewrite targeting only flagged overlapping phrases."""
    clean_phrases = [str(p).strip() for p in flagged_phrases if str(p).strip()]
    sections = [
        base_system.strip(),
        BASE_REWRITE_GUARDRAILS,
        _length_band_instruction(target_chars),
        _switches_instruction(embed_book=embed_book, opening_like_cta=opening_like_cta, book_name=book_name),
        (
            "【定向降重任务（局部重构，锁死未标红段落）】\n"
            "1. 仅对包含下方“标红重复片段”的句子和所在段落进行整段重新组织，更换主语、语序与表达方式，彻底消除重合。\n"
            "2. 未命中的其余段落尽量原样保留，不要无故重写已通过的优质部分。\n"
            "3. 不得通过删减关键事实、改变历史数据或无意义凑字数来降重。\n"
            "4. 必须彻底改写的标红片段：\n- " + ("\n- ".join(clean_phrases[:25]) if clean_phrases else "（未提供具体片段，请整体降低句式重合）")
        ),
    ]
    if source_facts:
        sections.append("【原文关键事实核对参考】\n- " + "\n- ".join(str(f) for f in source_facts[:15]))
    sections.append("【最终输出格式】只输出修改后的完整口播正文纯文本，不要输出解释或修改列表。")
    return "\n\n".join(part for part in sections if part)
