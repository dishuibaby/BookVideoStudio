"""Narrow recovery of image-prompt JSON, anchored to the user's known captions."""
import json
import re


LEGACY_IMAGE_OUTPUT_CONTRACT = r'''

【程序输出格式补充】
上述绘图规则继续完整执行。最后只输出合法 JSON 数组，不附加说明或 Markdown 围栏。
每项保留输入 id 和 cap，新增 desc_prompt。cap 的字句、换行和标点必须原样保留。
中文引号“”保持中文，不替换成英文引号。JSON 字符串内部的英文双引号须写成 \"，换行须写成 \n，反斜杠须写成 \\。
输出前检查全部条目、字符串转义和数组闭合。不要截断结果，不要改写 cap。
'''

IMAGE_OUTPUT_CONTRACT = r'''

【程序输出格式，以本节为准】
上述人物、场景和绘图内容规则继续完整执行。输入 cap 仅供理解每镜旁白。
仅输出合法 JSON 数组，每项只包含 id 和 desc_prompt，不要输出 cap，不复述或改写旁白。
例如：[{"id":1,"desc_prompt":"窗边的一位人物正在阅读"}]
id 必须与输入逐项对应，不缺项、不重复。不要输出 Markdown 或解释文字。
JSON 字符串中的英文双引号写成 \"，换行写成 \n，反斜杠写成 \\。
镜头可能在一段对白中间断开；不要替输入补引号、补句子或改动镜头顺序。
'''


def caption_variants(caption):
    """Only legacy echoes: allow a model to close/open a split quotation at an edge."""
    variants = {caption}
    balance = caption.count('“') - caption.count('”')
    if balance == 1:
        variants.add(caption + '”')
    elif balance == -1:
        variants.add('“' + caption)
    return variants | {quote_equivalent(v) for v in variants}


def caption_matches(returned, original):
    return isinstance(returned, str) and quote_equivalent(returned) in {quote_equivalent(v) for v in caption_variants(original)}


def quote_equivalent(text):
    # Only this typographic substitution is allowed; no whitespace, punctuation,
    # number, or wording normalization. The project's caption is never replaced.
    return text.translate(str.maketrans({"“": '"', "”": '"'}))


def strip_fence(raw):
    if not isinstance(raw, str):
        raise ValueError("模型返回内容不是文本")
    raw = raw.strip().lstrip("\ufeff")
    match = re.fullmatch(r"```(?:json)?\s*\n?(.*?)\s*```", raw, flags=re.S | re.I)
    return match.group(1).strip() if match else raw


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("模型返回了重复字段：" + key)
        result[key] = value
    return result


def image_prompt_json(raw, captions):
    raw = strip_fence(raw)
    try:
        return json.loads(raw, object_pairs_hook=unique_object)
    except json.JSONDecodeError:
        pass

    # Repair only complete cap strings matching an input caption. Re-encode its
    # known text as JSON, instead of guessing where arbitrary broken strings end.
    # Truncation, invented wording, ambiguous structure and broken desc_prompt
    # remain errors; there is no eval, generic JSON repair or network retry.
    repaired = raw
    for caption in captions:
        canonical = json.dumps(caption, ensure_ascii=False)
        for text in caption_variants(caption):
            for ascii_only in (False, True):
                encoded = json.dumps(text, ensure_ascii=ascii_only)
                candidates = {encoded, encoded.replace(r'\"', '"')}
                for candidate in candidates:
                    pattern = r'("cap"\s*:\s*)' + re.escape(candidate) + r'(?=\s*[,}])'
                    repaired = re.sub(pattern, lambda m: m.group(1) + canonical, repaired)
    try:
        return json.loads(repaired, object_pairs_hook=unique_object)
    except json.JSONDecodeError as e:
        raise ValueError("画面描述的返回格式无法安全解析；原始结果已保存，本批尚未开始生图或配音。") from e
