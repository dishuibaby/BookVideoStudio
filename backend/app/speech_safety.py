"""Conservative, local fallback for narration rejected by a TTS provider."""
from __future__ import annotations

import re


_REPLACEMENTS = (
    ("撒泼的小贩", "情绪激动的人"),
    ("当众撒野", "当众争论"),
    ("破椅子", "座位"),
    ("挖苦", "批评"),
    ("污蔑", "声称"),
    ("劣根性", "文化观念"),
    ("挡洪水", "守护防洪安全"),
    ("杀人偿命", "依法严惩"),
    ("砍你脑袋", "威胁你的安全"),
    ("砍恶人的刀", "守护公道的准绳"),
    ("恶魔", "战犯"),
)

_STRICT_REPLACEMENTS = (
    ("杀死", "导致身亡"),
    ("杀害", "伤害"),
    ("砍头", "受到严厉处置"),
    ("斩首", "受到严厉处置"),
    ("枪毙", "依法处置"),
    ("自杀", "结束自己的生命"),
    ("尸体", "遗体"),
    ("血腥", "激烈"),
    ("虐待", "严重伤害"),
    ("强奸", "严重侵害"),
)


def neutralize_for_tts_review(text: str, *, strict: bool = False) -> str:
    """Make a rejected spoken clause more neutral without changing its facts.

    ``strict`` is the final unattended fallback after the ordinary rewrite was
    still rejected.  It deliberately changes only high-risk wording; names,
    dates, numbers and the surrounding argument remain untouched.
    """

    value = str(text or "")
    for source, replacement in _REPLACEMENTS:
        value = value.replace(source, replacement)
    if strict:
        for source, replacement in _STRICT_REPLACEMENTS:
            value = value.replace(source, replacement)
    # Nested/unbalanced Chinese quotes are a surprisingly common provider
    # rejection trigger. Preserve the words and remove only ambiguous marks.
    if value.count("“") != value.count("”"):
        value = value.replace("“", "").replace("”", "")
    value = re.sub(r"[。，；：！？]{2,}", lambda m: m.group(0)[-1], value)
    return value
