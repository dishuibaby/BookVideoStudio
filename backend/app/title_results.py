"""Strict parsing and exact-cache recovery for AI title templates."""
from __future__ import annotations

import json
import re

from .core import digest
from .stepfun_compat import llm_input_variants, title_response_format


MAX_PERSON_NAME_CHARS = 12
MAX_HOOK_LINE_CHARS = 24
MAX_PROJECT_TITLE_CHARS = 5

TITLE_SYSTEM_PROMPT = '''
你是竖屏人物故事短视频的标题编辑。根据用户全文生成顶部两行钩子标题和一个开场人物名称。
标题必须与原文事实一致，简短、清晰，不得编造人物、数字、身份或结论。原文没有明确主人公时，人物名称返回空字符串。
每行钩子优先控制在 8～14 个字，确保竖屏中恰好显示两行；只有无法表达完整事实时才允许更长。
'''

TITLE_OUTPUT_CONTRACT = '''

【程序读取格式补充】
最终只输出一个合法 JSON 对象，不要输出分析、解释或 Markdown 围栏。
对象必须且只能包含：
- "person_name"：人物名称字符串，最多 12 个字；无法可靠识别时为空字符串。
- "hook_lines"：恰好两个非空字符串的数组，优先每行 8～14 个字，硬上限 24 个字。
'''

TRUNCATED = '标题结果被平台截断，尚未采用；可安全重试。'
INVALID = '没有读到完整有效的两行标题和人物名称，尚未采用。'


def project_title_from_copy(text, titles=None):
    """Return a short, filesystem-safe project label without another API call."""
    text = str(text or "").strip()
    titles = titles or {}
    candidates = [str(titles.get("person_name") or "")]
    hook = str(titles.get("hook_title") or "")
    candidates.extend(hook.splitlines())
    book = re.search(r"《([^》]{1,20})》", text)
    if book:
        candidates.append(book.group(1))
    candidates.extend(re.split(r"[。！？!?；;，,：:\n\r]", text))
    boilerplate = re.compile(r"^(大家好|朋友们|今天|我们|这次|接下来|你知道吗|有人说|如果你|其实|为什么)")
    for candidate in candidates:
        candidate = boilerplate.sub("", candidate.strip())
        candidate = re.sub(r"[\\/:*?\"<>|\s]+", "", candidate)
        candidate = re.sub(r"[“”‘’《》【】（）()，。！？、：；,.!?;:]+", "", candidate)
        if candidate:
            return candidate[:MAX_PROJECT_TITLE_CHARS]
    return "待识别"


def _json_value(raw: str):
    raw = raw.strip().lstrip('\ufeff')
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        opening = re.compile(r'^\s*(`{3,})([A-Za-z0-9_-]*)\s*$')
        fence = language = None
        lines = []
        blocks = []
        for line in raw.splitlines():
            marker = opening.fullmatch(line)
            if fence is None:
                if marker:
                    fence, language = marker[1], marker[2].lower()
                    lines = []
            elif marker and not marker[2] and len(marker[1]) >= len(fence):
                if language in ('', 'json'):
                    blocks.append('\n'.join(lines))
                fence = language = None
            else:
                lines.append(line)
        if fence is not None:
            raise ValueError(TRUNCATED)
        if not blocks:
            raise ValueError(INVALID)
        try:
            return json.loads(blocks[-1])
        except json.JSONDecodeError as error:
            raise ValueError(INVALID) from error


def parse_titles(raw, finish_reason=None):
    """Return normalized ``hook_title`` and ``person_name`` values."""
    if finish_reason in ('length', 'max_tokens'):
        raise ValueError(TRUNCATED)
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 2_000_000:
        raise ValueError(INVALID)
    value = _json_value(raw)
    if not isinstance(value, dict) or set(value) != {'person_name', 'hook_lines'}:
        raise ValueError(INVALID)
    person = value['person_name']
    lines = value['hook_lines']
    if not isinstance(person, str) or '\n' in person or '\r' in person:
        raise ValueError(INVALID)
    person = person.strip()
    if len(person) > MAX_PERSON_NAME_CHARS:
        raise ValueError(f"人物名称不能超过 {MAX_PERSON_NAME_CHARS} 个字")
    if not isinstance(lines, list) or len(lines) != 2:
        raise ValueError("顶部钩子标题必须恰好两行")
    normalized = []
    for line in lines:
        if not isinstance(line, str) or '\n' in line or '\r' in line or not line.strip():
            raise ValueError("顶部钩子标题必须恰好两行非空文字")
        line = line.strip()
        if len(line) > MAX_HOOK_LINE_CHARS:
            raise ValueError(f"钩子标题每行不能超过 {MAX_HOOK_LINE_CHARS} 个字")
        normalized.append(line)
    return {'hook_title': '\n'.join(normalized), 'person_name': person}


def cached_titles(store, config, system, text, scope):
    """Recover the newest successful exact title request, if still valid."""
    candidates = []
    response_format = title_response_format(config)
    for template in (system + TITLE_OUTPUT_CONTRACT, system):
        for inputs in llm_input_variants(config, digest(template), text, response_format):
            candidates.extend(
                attempt for attempt in store.matching_attempts('llm', scope, digest(inputs))
                if attempt['provider'] == config['id']
            )
    if not candidates:
        return None
    attempt = max(candidates, key=lambda item: (item['created'], item['id']))
    if attempt['status'] != 'succeeded':
        return None
    data = json.loads(attempt['data'])
    try:
        titles = parse_titles(data.get('raw_output'), data.get('finish_reason'))
    except ValueError:
        return None
    return titles, attempt['id']
