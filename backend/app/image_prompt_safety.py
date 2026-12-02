"""Shared safeguards for text-bearing objects in generated images."""

from __future__ import annotations

import re


NO_READABLE_TEXT_RULE = (
    "画面中不要出现任何可读文字/汉字/字母/数字/logo/水印，"
    "相关载体保持空白或仅用无文字图标/不可辨识模糊纹理。"
)

UPSTREAM_NO_READABLE_TEXT_GUIDANCE = f"""

## 防止图内乱码文字（强制）

当场景包含屏幕、便签、纸条、书页、招牌或其他可能承载文字的物体时，
`desc_prompt` 必须追加“{NO_READABLE_TEXT_RULE}”
不得要求这些载体显示具体的手写内容、台词、标语、标签文字或界面文字；
改为保持空白，或使用无文字图标、不可辨识的模糊纹理。
""".rstrip()


_CHINESE_TEXT_CARRIERS = (
    "屏幕", "荧幕", "显示器", "电脑", "手机", "平板", "界面", "便签", "纸条", "字条",
    "书页", "书本", "书籍", "报纸", "杂志", "文件", "文档", "信件", "信纸", "日记",
    "黑板", "白板", "招牌", "标牌", "牌匾", "路牌", "门牌", "广告牌", "海报", "横幅",
    "条幅", "标语", "菜单", "标签", "包装", "票据", "收据", "文字", "汉字", "字母",
    "数字", "手写", "水印", "徽标",
)

_ENGLISH_TEXT_CARRIER = re.compile(
    r"\b(?:screen|monitor|display|computer|phone|smartphone|tablet|interface|ui|"
    r"note|sticky\s+note|paper|page|book|newspaper|magazine|document|letter|diary|"
    r"blackboard|whiteboard|sign|signage|billboard|poster|banner|menu|label|package|"
    r"receipt|text|lettering|number|handwriting|logo|watermark)\b",
    re.IGNORECASE,
)


def has_text_carrier(prompt: str) -> bool:
    """Return whether a prompt contains an object likely to render fake text."""

    value = str(prompt or "")
    return any(word in value for word in _CHINESE_TEXT_CARRIERS) or bool(
        _ENGLISH_TEXT_CARRIER.search(value)
    )


def enforce_no_readable_text(prompt: str) -> str:
    """Append the positive no-text rule when a text-bearing object is requested."""

    value = str(prompt or "")
    if NO_READABLE_TEXT_RULE in value or not has_text_carrier(value):
        return value
    return value.rstrip() + "\n" + NO_READABLE_TEXT_RULE


_REVIEW_SENSITIVE_TERMS = re.compile(
    r"(?:吉卜力工作室|吉卜力|宫崎骏(?:式|风格)?|迪士尼(?:式|风格)?|"
    r"皮克斯(?:式|风格)?|漫威(?:式|风格)?|DC(?:漫画)?|真实名人肖像|"
    r"血腥|尸体|骷髅|枪支|枪械|刀具|爆炸物|政治标语|政治符号)",
    re.IGNORECASE,
)
_POLITICAL_MILITARY_TERMS = re.compile(
    r"(?:政治|政党|国民党|共产党|党派|党徽|党旗|军官|军装|士兵|军人|军队|部队|"
    r"战场|战争|战役|作战|指挥所|司令部|军营|武装|枪|炮|坦克|战机|导弹|军舰|"
    r"革命|政变|抗日|解放战争|领袖|总书记|主席|阅兵|制服徽章|军事标语)",
    re.IGNORECASE,
)
_QUOTED_COPY = re.compile(r"[\"“「『][^\"”」』\r\n]{1,80}[\"”」』]")


def neutralize_for_content_review(prompt: str) -> str:
    """Create a conservative one-time retry prompt after provider review.

    The retry deliberately drops named artists/brands, quoted copy and unsafe
    visual props while retaining the original scene, composition and lighting.
    It never changes narration text and always asks for an original fictional
    illustration without readable text or identifiable real people.
    """

    original = str(prompt or "")
    if _POLITICAL_MILITARY_TERMS.search(original):
        # Do not perform token-by-token substitutions here: the remaining
        # sentence can still describe the same rejected event.  A complete,
        # deterministic rewrite is safer and keeps the narration untouched.
        return (
            "原创虚构的中性历史氛围画面。普通人物在朴素室内空间或城市公共环境中交流，"
            "人物采用远景或不露脸构图，穿无标识的日常服饰；背景使用抽象布景与柔和自然光，"
            "中景构图，克制的纪实摄影质感，不对应具体真实人物、团体或事件。\n"
            + NO_READABLE_TEXT_RULE
        )
    value = _QUOTED_COPY.sub("空白内容", original)
    value = _REVIEW_SENSITIVE_TERMS.sub("中性视觉元素", value)
    value = re.sub(r"\s+", " ", value).strip(" ，。；;、")
    if len(value) < 8:
        value = "与旁白主题相关的安静环境和日常物件，中景构图，柔和自然光"
    prefix = "原创中性插画，使用虚构人物或不露脸人物，不对应任何真实人物或现有作品。"
    suffix = "画面保持中性、日常、原创，不包含可识别身份信息或危险行为。"
    # Step Image accepts at most 512 characters. Leave room for the mandatory
    # no-readable-text rule appended below and for provider-side serialization.
    value = value[:300]
    return enforce_no_readable_text(prefix + value + "。" + suffix)
