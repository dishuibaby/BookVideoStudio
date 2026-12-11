"""Deterministic storyboard rules shared by generation and validation.

The policy deliberately operates on the user's original text and never
rewrites it.  Provider calls remain the responsibility of the UI/workflow;
this module only selects a tier, normalizes safe short shots, and reports
long-shot risks before paid material generation starts.
"""
from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from typing import Iterable

from .core import Shot, digest


MIN_SHORT_SHOT_CHARS = 15
MAX_SHOT_CHARS = 80
MAX_SHOT_SECONDS = 20.0
NARRATION_CHARS_PER_SECOND = 4.5


@dataclass(frozen=True)
class StoryboardTier:
    max_text_chars: int | None
    min_shot_chars: int
    max_shot_chars: int


STORYBOARD_TIERS = (
    StoryboardTier(1_200, 25, 45),
    StoryboardTier(2_000, 30, 50),
    StoryboardTier(3_500, 40, 60),
    StoryboardTier(None, 50, 80),
)


@dataclass(frozen=True)
class StoryboardPolicy:
    char_count: int
    min_shot_chars: int
    max_shot_chars: int
    min_shots: int
    max_shots: int
    compact: bool = False
    keep_opening: bool = True

    @property
    def chars_rule(self) -> str:
        return (
            f"全文按非空白字符计算为 {self.char_count} 字；"
            f"单镜建议 {self.min_shot_chars}～{self.max_shot_chars} 字，"
            "优先保证语义完整。"
        )

    @property
    def rhythm_rule(self) -> str:
        if not self.keep_opening:
            return "过短的开头可与紧邻下一句同镜。按同一场景合并相邻句子，不改写、丢失或重排原文。"
        if self.compact:
            return (
                "首个完整句独立成镜；此后只有场景、人物焦点或叙事阶段变化时才换镜。"
                "同一画面能承载的相邻句子合在一镜，镜数尽量靠近目标区间下限。"
                "不得改写、丢失或重排原文。"
            )
        return (
            "首个完整句必须独立成镜；其后按同一视觉场景合并 1～3 句；"
            f"除首镜外，少于 {MIN_SHORT_SHOT_CHARS} 字的短镜优先与相邻镜头合并，"
            "不得改写、丢失或重排原文。"
        )


@dataclass(frozen=True)
class LongShotIssue:
    shot_index: int
    char_count: int
    duration_seconds: float
    duration_source: str
    over_char_limit: bool
    over_duration_limit: bool


def content_char_count(text: str) -> int:
    """Count non-whitespace characters, matching the reference tool."""
    return len(re.sub(r"\s+", "", str(text or "")))


def storyboard_policy_for_text(text: str, *, compact: bool = False,
                               char_range: tuple[int, int] | None = None) -> StoryboardPolicy:
    count = content_char_count(text)
    tier = next(
        item for item in STORYBOARD_TIERS
        if item.max_text_chars is None or count <= item.max_text_chars
    )
    min_chars, max_chars = char_range or ((55, 80) if compact else (tier.min_shot_chars, tier.max_shot_chars))
    keep_opening = char_range is None or min_chars < 45
    if (compact or char_range) and count and keep_opening:
        opening_end = first_sentence_end(text)
        remaining = content_char_count(text[opening_end:])
        minimum = 1 + math.ceil(remaining / max_chars)
        maximum = 1 + math.ceil(remaining / min_chars)
    elif count:
        minimum = math.ceil(count / max_chars)
        maximum = math.ceil(count / min_chars)
    else:
        minimum = maximum = 0
    return StoryboardPolicy(
        char_count=count,
        min_shot_chars=min_chars,
        max_shot_chars=max_chars,
        min_shots=minimum,
        max_shots=maximum,
        compact=compact,
        keep_opening=keep_opening,
    )


def expected_shot_range(text: str) -> tuple[int, int]:
    policy = storyboard_policy_for_text(text)
    return policy.min_shots, policy.max_shots


def first_sentence_end(text: str) -> int:
    """Return the exclusive end of the first sentence, including end quotes."""
    match = re.search(r"[.!?。！？]", text or "")
    if not match:
        return len(text or "")
    end = match.end()
    closing = "”’\"'〉》】〕）)]」』"
    while end < len(text) and text[end] in closing:
        end += 1
    return end


def first_sentence_is_independent(text: str, shots: Iterable[Shot]) -> bool:
    values = list(shots)
    if not values:
        return not (text or "").strip()
    end = first_sentence_end(text)
    return values[0].text == (text or "")[:end]


def _merged_shot(left: Shot, right: Shot) -> Shot:
    merged = copy.deepcopy(left)
    merged.text = left.text + right.text
    if (
        len(left.source_range) == 2
        and len(right.source_range) == 2
        and left.source_range[1] == right.source_range[0]
    ):
        merged.source_range = [left.source_range[0], right.source_range[1]]
    else:
        merged.source_range = []
    return merged


_SPLIT_PUNCTUATION=frozenset("。！？!?；;，,、：:\n")
_CLOSING_PUNCTUATION=frozenset("”’\"'〉》】〕）)]」』")


def _char_boundary(text: str, target_count: int) -> int:
    """Return an exact string boundary after ``target_count`` non-space chars."""
    count=0
    for index,char in enumerate(text,1):
        if not char.isspace():count+=1
        if count>=target_count:
            while index<len(text) and text[index].isspace():index+=1
            return index
    return len(text)


def _semantic_boundary(text: str, target_count: int, max_count: int) -> int:
    """Choose nearby punctuation while never exceeding the adaptive cap."""
    count=0;candidates=[]
    for index,char in enumerate(text,1):
        if not char.isspace():count+=1
        if count>max_count:break
        if char in _SPLIT_PUNCTUATION:
            end=index
            while end<len(text) and text[end] in _CLOSING_PUNCTUATION:end+=1
            strength=0 if char in "。！？!?；;\n" else 1
            candidates.append((abs(count-target_count),strength,-count,end))
    if candidates:return min(candidates)[-1]
    return _char_boundary(text,target_count)


def normalize_long_shots(shots: Iterable[Shot], *, max_chars: int, keep_opening: bool = True) -> list[Shot]:
    """Split new overlong shots without rewriting or dropping source text.

    The first complete sentence remains independent even when unusually long;
    the existing long-shot confirmation handles that exceptional risk.  This
    function runs before media generation, so no generated asset is silently
    discarded or reassigned.
    """
    if type(max_chars) is not int or max_chars<1:raise ValueError("单镜字数上限无效")
    result=[]
    for shot_index,shot in enumerate(shots):
        if (shot_index == 0 and keep_opening) or content_char_count(shot.text)<=max_chars:
            result.append(copy.deepcopy(shot));continue
        remaining=shot.text;offset=0
        while content_char_count(remaining)>max_chars:
            count=content_char_count(remaining);pieces=math.ceil(count/max_chars)
            target=math.ceil(count/pieces)
            boundary=_semantic_boundary(remaining,target,max_chars)
            if boundary<=0 or boundary>=len(remaining):
                boundary=_char_boundary(remaining,min(max_chars,count))
            text=remaining[:boundary]
            source_range=(
                [shot.source_range[0]+offset,shot.source_range[0]+offset+boundary]
                if len(shot.source_range)==2 else []
            )
            result.append(Shot(text=text,source_range=source_range,reference=shot.reference,
                               motion=shot.motion,dynamics_override=copy.deepcopy(shot.dynamics_override)))
            remaining=remaining[boundary:];offset+=boundary
        if remaining:
            source_range=(
                [shot.source_range[0]+offset,shot.source_range[1]]
                if len(shot.source_range)==2 else []
            )
            result.append(Shot(text=remaining,source_range=source_range,reference=shot.reference,
                               motion=shot.motion,dynamics_override=copy.deepcopy(shot.dynamics_override)))
    return result


def normalize_short_shots(
    shots: Iterable[Shot],
    *,
    min_chars: int = MIN_SHORT_SHOT_CHARS,
    max_chars: int | None = None,
    keep_opening: bool = True,
) -> list[Shot]:
    """Compare neighboring combinations without crossing the opening or cap."""
    result = [copy.deepcopy(shot) for shot in shots]
    if max_chars is None:
        max_chars = storyboard_policy_for_text("".join(shot.text for shot in result)).max_shot_chars
    first = int(keep_opening)
    target = (min_chars + max_chars) / 2
    while len(result) > first + 1:
        lengths = [content_char_count(shot.text) for shot in result]
        candidates = [
            (min(lengths[i], lengths[i + 1]), abs(lengths[i] + lengths[i + 1] - target), i)
            for i in range(first, len(result) - 1)
            if min(lengths[i], lengths[i + 1]) < min_chars and lengths[i] + lengths[i + 1] <= max_chars
        ]
        if not candidates:
            break
        _, _, index = min(candidates)
        result[index:index + 2] = [_merged_shot(result[index], result[index + 1])]
    return result


def clean_storyboard_narration(text: str) -> str:
    return "\n".join(line for line in text.strip().splitlines() if line.strip())


def estimate_duration_seconds(
    text: str,
    speed: float = 1.0,
    *,
    chars_per_second: float = NARRATION_CHARS_PER_SECOND,
) -> float:
    if speed <= 0 or chars_per_second <= 0:
        raise ValueError("语速和每秒字数必须大于 0")
    return content_char_count(text) / chars_per_second / speed


def long_shot_issues(
    shots: Iterable[Shot],
    speed: float = 1.0,
    *,
    max_chars: int = MAX_SHOT_CHARS,
    max_seconds: float = MAX_SHOT_SECONDS,
) -> list[LongShotIssue]:
    """Report every shot that needs explicit user acknowledgement.

    Existing generated audio uses its measured duration.  Before audio exists,
    duration is estimated deterministically from text and selected speech speed.
    """
    issues = []
    for index, shot in enumerate(shots, 1):
        count = content_char_count(shot.text)
        if shot.audio and shot.duration_us > 0:
            duration = shot.duration_us / 1_000_000
            source = "actual"
        else:
            duration = estimate_duration_seconds(shot.text, speed)
            source = "estimated"
        over_chars = count > max_chars
        over_duration = duration > max_seconds
        if over_chars or over_duration:
            issues.append(LongShotIssue(
                shot_index=index,
                char_count=count,
                duration_seconds=duration,
                duration_source=source,
                over_char_limit=over_chars,
                over_duration_limit=over_duration,
            ))
    return issues


def long_shot_approval_signature(shots: Iterable[Shot], speed: float = 1.0) -> str:
    """Bind one approval to the exact narration layout and risk set shown.

    Prompt/image edits do not invalidate an approval.  Text, order, speed and
    newly measured audio that creates/removes a >20s risk do invalidate it.
    This prevents an old dialog for one shot from authorizing newly added long
    shots while avoiding needless re-confirmation for harmless media changes.
    """

    values = list(shots)
    issues = long_shot_issues(values, speed)
    return digest({
        "speed": float(speed),
        "shots": [(shot.id, shot.text) for shot in values],
        "risks": [
            (
                item.shot_index,
                values[item.shot_index - 1].id,
                item.over_char_limit,
                item.over_duration_limit,
            )
            for item in issues
        ],
    })
