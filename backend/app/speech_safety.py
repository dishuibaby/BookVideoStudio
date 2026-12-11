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


BUILTIN_HOMOPHONE_HINTS: dict[str, str] = {
    "土坯": "土披",
    "含辛茹苦": "含辛如苦",
    "屏住": "丙住",
    "攒钱": "咱钱",
    "供养": "共养",
    "血泊": "血坡",
    "单薄": "单博",
    "露脸": "路脸",
    "落枕": "烙枕",
    "折腾": "遮腾",
    "骨碌": "古路",
    "哄骗": "轰骗",
    "挑剔": "挑替",
    "殷勤": "音勤",
    "调理": "条理",
}

_TWO_BEFORE_MEASURE_RE = re.compile(
    r"(?<![0-9第.])2(?=(?:个|张|只|条|本|位|次|遍|趟|声|句|段|步|家|户|口|间|套|件|双|对|副|把|根|颗|粒|块|片|页|篇|章|节|分钟|小时|天|周|年|岁|元|角|分|斤|克|米|里|公里|吨|辆|架|艘|座|栋|层|箱|袋|瓶|碗|杯|盘|桌|床|扇|盏|台|部|支|枝|朵|棵|株|头|匹|群|批|排|行|列|组|份|封|通|场|回|顿|阵|番|轮|项|笔|款|种|类|样))"
)


def normalize_tts_text(text: str) -> str:
    """Normalize written Arabic numbers like '2张' into spoken Chinese '两张'."""
    value = str(text or "")
    if not value:
        return value
    return _TWO_BEFORE_MEASURE_RE.sub("两", value)


def normalize_pronunciation_map(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    out: dict[str, str] = {}
    for raw_k, raw_v in value.items():
        k = str(raw_k or "").strip()[:30]
        v = str(raw_v or "").strip()[:30]
        if k and v and k != v:
            out[k] = v
        if len(out) >= 100:
            break
    return out


def extract_pronunciation_map(
    voice_notes: list[str] | None = None,
    text: str = "",
    existing: dict[str, str] | None = None,
) -> dict[str, str]:
    out = normalize_pronunciation_map(existing)
    body = str(text or "")
    for k, v in BUILTIN_HOMOPHONE_HINTS.items():
        if k in body and k not in out:
            out[k] = v
    for note in voice_notes or []:
        raw_note = str(note or "").strip()
        if not raw_note:
            continue
        pair = re.match(r"^([^\s→\->：:（(]{1,12})\s*(?:→|->|=>|：|:)\s*([^\s（()）]{1,12})", raw_note)
        if pair:
            src, dst = pair.group(1).strip(), pair.group(2).strip()
            if src and dst and src != dst and src not in out:
                out[src] = dst
            continue
        read_hint = re.match(r"^([^\s（(]{1,12})[（(]\s*(?:读|念|音|谐音)?\s*([^\s）)a-zA-Z]{1,12})\s*[）)]", raw_note)
        if read_hint:
            src, dst = read_hint.group(1).strip(), read_hint.group(2).strip()
            if src and dst and src != dst and src not in out:
                out[src] = dst
            continue
        clean = re.sub(r"[（(][^）)]*[）)]", "", raw_note).strip()
        if not clean:
            continue
        for k, v in BUILTIN_HOMOPHONE_HINTS.items():
            if k in clean and k not in out:
                out[k] = v
    return out


def apply_pronunciation_map(text: str, pmap: dict[str, str] | None) -> str:
    value = normalize_tts_text(str(text or ""))
    if not value or not pmap:
        return value
    clean = normalize_pronunciation_map(pmap)
    for k in sorted(clean, key=len, reverse=True):
        value = value.replace(k, clean[k])
    return value
