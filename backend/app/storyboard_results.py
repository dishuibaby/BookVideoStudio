"""Read complete final storyboard lists without changing the user's text."""
import json
import re
from .core import Shot, digest, split_by_anchors
from .stepfun_compat import (llm_input_variants,storyboard_id_response_format,
                             storyboard_response_format)

LEGACY_STORYBOARD_OUTPUT_CONTRACT = '''

【程序读取格式补充】
请继续遵守上面的全部分镜规则，最终只输出一个合法 JSON 字符串数组。
数组中每项是对应镜头的原文结尾锚点。不要输出分析、解释、候选方案、Markdown 围栏或完整旁白。
只保留最终选定的一版。必须覆盖全部原文，包括结尾；不要改写原文中的字句和标点。
'''

STORYBOARD_OUTPUT_CONTRACT = '''

【程序断点编号协议（优先级最高）】
用户消息是一个 JSON 对象：original_text 是不得改写的完整原文，boundaries 是程序已经编号的合法断点。
请继续遵守上面的全部分镜规则，但最终只能从 boundaries 中选择断点，并只输出断点 id 组成的合法 JSON 字符串数组，例如 ["B001","B006","B010"]。
id 必须严格递增、不得重复；最后一项必须是 is_final=true 的全文结尾断点。不要输出原文字锚点、完整旁白、分析、解释或 Markdown 围栏。
断点 id 在本次请求中唯一，因此即使原文出现相同句子，也必须按它在全文中的实际位置选择对应 id。

【旧锚点兼容规则】
如果旧版调用要求返回原文字锚点，非末尾锚点必须在去除中文双引号后的全文中唯一；发现重复时向前扩展到 30～50 字，直到能够唯一定位。不得用同一个短句充当两个位置的锚点。
'''

TRUNCATED = '分镜结果被平台截断，尚未采用。原文和已返回内容已保存；可重试 AI 分镜，或切换“按段落分镜”。'
INVALID = '没有读到完整的最终分镜清单。原文和模型结果已保存，尚未开始生成图片或配音；可重试 AI 分镜，或切换“按段落分镜”。'


class SavedStoryboardInvalid(ValueError):
    """A paid result exists but still cannot be repaired locally."""

    def __init__(self, attempt_id, reason):
        self.attempt_id = str(attempt_id)
        self.reason = str(reason)
        super().__init__(
            "平台分镜结果已经保存，但本地仍无法安全恢复："
            f"{self.reason}。未再次调用 AI；可改用按段落分镜，或明确选择重新生成 AI 分镜。"
        )


def storyboard_boundaries(text):
    """Return stable IDs for natural punctuation boundaries in ``text``."""

    if not isinstance(text, str) or not text.strip():
        raise ValueError("项目文案为空，无法建立分镜断点")
    points=[];punctuation=frozenset("，,。！？!?；;：:\n")
    for index,character in enumerate(text):
        if character not in punctuation:continue
        end=index+1
        while end<len(text) and text[end] in "”’）】》」』":end+=1
        points.append(end)
    points.append(len(text))
    points=sorted(set(point for point in points if 0<point<=len(text)))
    width=max(3,len(str(len(points))));result=[]
    for number,end in enumerate(points,1):
        context=text[max(0,end-48):end].replace("\r"," ").replace("\n","↵")
        result.append({"id":f"B{number:0{width}d}","end":end,"context":context,
                       "is_final":end==len(text)})
    return result


def storyboard_request_payload(text):
    """Build the new position-safe request while preserving the exact text."""

    return json.dumps({"original_text":text,"boundaries":storyboard_boundaries(text)},
                      ensure_ascii=False,separators=(",",":"))


def split_by_boundary_ids(text,boundary_ids):
    if not isinstance(boundary_ids,list) or not boundary_ids or not all(
        isinstance(value,str) and value for value in boundary_ids
    ):raise ValueError("分镜结果必须是非空断点编号数组")
    lookup={item["id"]:item["end"] for item in storyboard_boundaries(text)}
    try:ends=[lookup[value] for value in boundary_ids]
    except KeyError as error:raise ValueError(f"模型返回了不存在的断点编号：{error.args[0]}") from None
    if len(set(boundary_ids))!=len(boundary_ids) or any(
        left>=right for left,right in zip(ends,ends[1:])
    ):raise ValueError("分镜断点编号必须严格递增且不能重复")
    if ends[-1]!=len(text):raise ValueError("模型分镜没有选择全文结尾断点")
    shots=[];start=0
    for end in ends:
        shots.append(Shot(text=text[start:end],source_range=[start,end]));start=end
    if "".join(shot.text for shot in shots)!=text:raise ValueError("分镜断点未能完整覆盖原文")
    return shots


def parse_storyboard(raw, text, finish_reason=None, *, boundary_ids_only=False):
    if finish_reason in ('length', 'max_tokens'):
        raise ValueError(TRUNCATED)
    if not isinstance(raw, str) or not raw.strip() or len(raw) > 2_000_000:
        raise ValueError(INVALID)
    raw = raw.strip().lstrip('\ufeff')
    try:
        anchors = json.loads(raw)
    except json.JSONDecodeError:
        # Follow Markdown fence boundaries, so quoted examples or closing fences
        # cannot accidentally turn surrounding prose into a JSON candidate.
        opening = re.compile(r'^\s*(`{3,})([A-Za-z0-9_-]*)\s*$')
        fence = language = None
        lines = [];blocks = []
        for line in raw.splitlines():
            marker = opening.fullmatch(line)
            if fence is None:
                if marker:
                    fence, language = marker[1], marker[2].lower();lines = []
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
        # Models may revise a draft several times. Only the final complete block
        # is eligible; never fall back to an earlier plan if the final one fails.
        try:
            anchors = json.loads(blocks[-1])
        except json.JSONDecodeError as error:
            raise ValueError(INVALID) from error
    if isinstance(anchors,list) and anchors and all(
        isinstance(value,str) and re.fullmatch(r"B\d{3,}",value) for value in anchors
    ):
        return split_by_boundary_ids(text,anchors)
    if boundary_ids_only:
        raise ValueError("模型没有按断点编号返回分镜；结果已保存，未采用")
    return split_by_anchors(text,anchors)


def cached_storyboard(store, config, system, text, scope):
    """Reuse or locally repair exact new and legacy paid results."""
    candidates = {}
    response_format = storyboard_response_format(config)
    id_response_format=storyboard_id_response_format(config)
    requests=(
        (system+STORYBOARD_OUTPUT_CONTRACT,storyboard_request_payload(text),True,id_response_format),
        (system+LEGACY_STORYBOARD_OUTPUT_CONTRACT,text,False,response_format),
        (system,text,False,response_format),
    )
    for template,user,boundary_ids_only,request_format in requests:
        for inputs in llm_input_variants(config,digest(template),user,request_format):
            for attempt in store.matching_attempts('llm',scope,digest(inputs)):
                if attempt['provider']==config['id']:
                    candidates[attempt['id']] = (attempt,boundary_ids_only)
    if not candidates:
        return None
    attempt,boundary_ids_only=max(candidates.values(),key=lambda value:(value[0]['created'],value[0]['id']))
    if attempt['status'] != 'succeeded':
        return None
    data = json.loads(attempt['data'])
    try:
        shots=parse_storyboard(data.get('raw_output'),text,data.get('finish_reason'),
                               boundary_ids_only=boundary_ids_only)
    except ValueError as error:
        raise SavedStoryboardInvalid(attempt['id'],error) from error
    return shots, attempt['id']
