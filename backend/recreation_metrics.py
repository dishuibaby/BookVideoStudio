"""Fast (<1ms) mechanical diagnostics for Chinese short-video script recreation.

Adapted from ai-book-video-script-recreator/scripts/text_metrics.py with an
O(N + M) 4-gram hash-indexed longest common span detector.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable

SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?；;])\s*|\n+")
CLAUSE_SPLIT_RE = re.compile(r"[，,。！？!?；;：:\n]+")
AI_CLICHE_PATTERNS = (
    r"值得一提的是",
    r"不仅如此",
    r"总而言之",
    r"综上所述",
    r"归根结底",
    r"让我们一起",
    r"在[^，。！？\n]{1,12}的世界里",
    r"内在消耗",
    r"情感内耗",
    r"情绪价值",
    r"认知重塑",
    r"底层逻辑",
    r"深度赋能",
    r"人际边界",
    r"开启[^，。！？\n]{1,10}之旅",
)
AI_CLICHE_RE = re.compile("|".join(AI_CLICHE_PATTERNS))
ARABIC_NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
CHINESE_NUMBER = r"[一二三四五六七八九十百千万亿两〇零]+"
NUMBER_UNIT = (
    r"(?:年|月|日|天|小时|分钟|秒|岁|个|位|条|本|册|套|次|元|块|%|％|"
    r"颗|人|层|首|集|页|章|节|段|斤|公斤|克|毫升|米|厘米|公里|万|亿)"
)
NUMBER_RE = re.compile(
    rf"(?<![A-Za-z0-9])(?:{ARABIC_NUMBER}{NUMBER_UNIT}?|{CHINESE_NUMBER}{NUMBER_UNIT})"
)


NON_ALNUM_RE = re.compile(r"[^\w]|_", re.UNICODE)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or ""))
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\t\u00A0\u3000]+", " ", text)
    text = re.sub(r" +", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def effective_text(text: str) -> str:
    return NON_ALNUM_RE.sub("", normalize(text)).lower()


def _effective_norm(norm_text: str) -> str:
    return NON_ALNUM_RE.sub("", norm_text).lower()


def remove_approved(text: str, approved: Iterable[str]) -> str:
    result = normalize(text)
    for span in approved:
        span_norm = normalize(span)
        if span_norm:
            result = result.replace(span_norm, "")
    return result


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in SENTENCE_SPLIT_RE.split(normalize(text)) if s.strip()]


def repeated_sentences(source: str, draft: str, min_chars: int = 8) -> list[str]:
    source_set = {
        eff
        for sentence in split_sentences(source)
        if len(eff := _effective_norm(sentence)) >= min_chars
    }
    matches: list[str] = []
    for sentence in split_sentences(draft):
        eff = _effective_norm(sentence)
        if len(eff) >= min_chars and eff in source_set:
            matches.append(sentence)
    return matches


def ngrams(text: str, n: int = 4) -> set[str]:
    eff = _effective_norm(text)
    if len(eff) < n:
        return {eff} if eff else set()
    return {eff[i : i + n] for i in range(len(eff) - n + 1)}


def jaccard_ngrams(source: str, draft: str, n: int = 4) -> float:
    a, b = ngrams(source, n), ngrams(draft, n)
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def longest_common_substring(source: str, draft: str) -> tuple[int, str]:
    """Find longest common effective span in near-O(N+M) time using k-gram indexing."""
    a, b = effective_text(source), effective_text(draft)
    if not a or not b:
        return 0, ""
    if len(a) < 4 or len(b) < 4:
        # Short-string fallback
        if len(a) > len(b):
            a, b = b, a
        for length in range(len(a), 0, -1):
            for i in range(len(a) - length + 1):
                sub = a[i : i + length]
                if sub in b:
                    return length, sub
        return 0, ""

    k = 4
    index: dict[str, list[int]] = {}
    for idx in range(len(a) - k + 1):
        gram = a[idx : idx + k]
        index.setdefault(gram, []).append(idx)

    best_len = 0
    best_span = ""
    len_a, len_b = len(a), len(b)
    j = 0
    while j <= len_b - k:
        gram = b[j : j + k]
        positions = index.get(gram)
        if not positions:
            j += 1
            continue
        local_best = 0
        for pos in positions:
            # Skip redundant interior checks if already inside a longer match
            if pos > 0 and j > 0 and a[pos - 1] == b[j - 1]:
                continue
            ext = k
            while pos + ext < len_a and j + ext < len_b and a[pos + ext] == b[j + ext]:
                ext += 1
            if ext > local_best:
                local_best = ext
            if ext > best_len:
                best_len = ext
                best_span = b[j : j + ext]
        j += max(1, local_best - k + 1) if local_best >= k else 1

    if best_len == 0:
        # Check 1..3 char match only if no 4-gram matched
        for length in (3, 2, 1):
            for i in range(len_b - length + 1):
                sub = b[i : i + length]
                if sub in a:
                    return length, sub
    return best_len, best_span


def number_tokens(text: str) -> list[str]:
    return NUMBER_RE.findall(normalize(text))


def multiset_difference(left: list[str], right: list[str]) -> list[str]:
    remaining = list(right)
    diff: list[str] = []
    for token in left:
        try:
            remaining.remove(token)
        except ValueError:
            diff.append(token)
    return diff


def detect_ai_cliches(text: str) -> list[str]:
    normalized = normalize(text)
    return list(dict.fromkeys(match.group(0) for match in AI_CLICHE_RE.finditer(normalized)))


def detect_long_breath_clauses(text: str, max_chars: int = 25) -> list[str]:
    clauses: list[str] = []
    for raw in CLAUSE_SPLIT_RE.split(normalize(text)):
        piece = raw.strip()
        if len(_effective_norm(piece)) > max_chars:
            clauses.append(piece)
    return clauses


def detect_long_paragraphs(text: str, max_chars: int = 100) -> list[dict[str, Any]]:
    paragraphs = [p.strip() for p in re.split(r"\n+", normalize(text)) if p.strip()]
    long_items: list[dict[str, Any]] = []
    for idx, para in enumerate(paragraphs, start=1):
        eff_len = len(_effective_norm(para))
        if eff_len > max_chars:
            long_items.append(
                {
                    "paragraph_index": idx,
                    "effective_chars": eff_len,
                    "preview": para[:28] + ("…" if len(para) > 28 else ""),
                }
            )
    return long_items


def detect_polyphones(text: str, watchlist: Iterable[str]) -> list[str]:
    normalized = normalize(text)
    hits: list[str] = []
    for word in watchlist:
        w = str(word or "").strip()
        if w and w in normalized and w not in hits:
            hits.append(w)
    return hits


def analyze_recreation(
    source: str,
    draft: str,
    approved: Iterable[str] = (),
    chars_per_minute: int = 280,
    polyphone_watchlist: Iterable[str] = (),
) -> dict[str, Any]:
    if chars_per_minute <= 0:
        raise ValueError("chars_per_minute must be positive")
    source_norm = normalize(source)
    draft_norm = normalize(draft)
    approved_list = tuple(approved)
    source_overlap = remove_approved(source_norm, approved_list) if approved_list else source_norm
    draft_overlap = remove_approved(draft_norm, approved_list) if approved_list else draft_norm

    source_count = len(effective_text(source_norm))
    draft_count = len(effective_text(draft_norm))
    longest_len, longest_text = longest_common_substring(source_overlap, draft_overlap)
    source_numbers = number_tokens(source_norm)
    draft_numbers = number_tokens(draft_norm)

    return {
        "notice": "仅作编辑诊断参考，不代表原创度认证或平台审核结论。",
        "effective_characters": {
            "source": source_count,
            "draft": draft_count,
            "draft_change_ratio": round((draft_count - source_count) / source_count, 4) if source_count else None,
        },
        "estimated_ai_voice_seconds": round(draft_count / chars_per_minute * 60),
        "estimated_ai_voice_minutes": round(draft_count / chars_per_minute, 2),
        "literal_overlap": {
            "character_4gram_jaccard_hint": round(jaccard_ngrams(source_overlap, draft_overlap, 4), 4),
            "longest_common_effective_span_length": longest_len,
            "longest_common_effective_span": longest_text,
            "repeated_full_sentences": repeated_sentences(source_overlap, draft_overlap),
        },
        "number_tokens": {
            "source": source_numbers,
            "draft": draft_numbers,
            "missing_from_draft": multiset_difference(source_numbers, draft_numbers),
            "new_in_draft": multiset_difference(draft_numbers, source_numbers),
        },
        "voice_and_rhythm_hints": {
            "ai_cliche_hits": detect_ai_cliches(draft_norm),
            "long_breath_clauses": detect_long_breath_clauses(draft_norm),
            "long_paragraphs": detect_long_paragraphs(draft_norm),
            "polyphone_hits": detect_polyphones(draft_norm, polyphone_watchlist),
        },
    }
