"""Provider capability hints that keep StepFun opt-in and legacy flows stable."""
from __future__ import annotations

import re

from .core import chunk_text


STEPFUN_IMAGE_RATIOS = ("16:9", "4:3", "1:1", "3:4", "9:16")
STEPFUN_IMAGE_SHUTDOWN = "StepFun 图片模型将于 2026-10-10 下线，仅建议用于临时测试。"
STEPFUN_TTS_SUBTITLE_NOTICE = "StepFun TTS 本身不返回时间戳字幕；ASR 对齐默认关闭，音频生成后需导入 SRT 或手动校对。"
STEPFUN_DEFAULT_VOICE = "cixingnansheng"
LEGACY_DEFAULT_VOICES = frozenset(("male-qn-qingse", "zh_female_vv_uranus_bigtts"))
# The StepFun account API lists cloned voices only.  Official voices are a
# provider capability, not account-owned data, so keep them out of SQLite and
# merge them into each StepFun selector at display time.  This snapshot comes
# from StepFun's official TTS guide and every entry below is explicitly marked
# as supporting stepaudio-2.5-tts:
# https://platform.stepfun.com/docs/zh/guides/developer/tts
STEPFUN_OFFICIAL_VOICES = (
    ("磁性男声", "cixingnansheng"),
    ("Vibrant Youth", "vibrant-youth"),
    ("Lively Girl", "lively-girl"),
    ("Soft-spoken Gentleman", "soft-spoken-gentleman"),
    ("Magnetic-voiced Male", "magnetic-voiced-male"),
    ("自信男声", "zixinnansheng"),
    ("气质温婉", "elegantgentle-female"),
    ("活力轻快", "livelybreezy-female"),
    ("温柔男声", "wenrounansheng"),
    ("温柔公子", "wenrougongzi"),
    ("元气男声", "yuanqinansheng"),
    ("经典女声", "jingdiannvsheng"),
    ("温柔熟女", "wenroushunv"),
    ("甜美女声", "tianmeinvsheng"),
    ("清纯少女", "qingchunshaonv"),
    ("元气少女", "yuanqishaonv"),
    ("邻家姐姐", "linjiajiejie"),
    ("正派青年", "zhengpaiqingnian"),
    ("青年大学生", "qingniandaxuesheng"),
    ("播音男声", "boyinnansheng"),
    ("儒雅男士", "ruyananshi"),
    ("深沉男音", "shenchennanyin"),
    ("亲切女声", "qinqienvsheng"),
    ("温柔女声", "wenrounvsheng"),
    ("机灵少女", "jilingshaonv"),
    ("软萌女声", "ruanmengnvsheng"),
    ("优雅女声", "youyanvsheng"),
    ("冷艳御姐", "lengyanyujie"),
    ("爽快姐姐", "shuangkuaijiejie"),
    ("文静学姐", "wenjingxuejie"),
    ("邻家妹妹", "linjiameimei"),
    ("知性姐姐", "zhixingjiejie"),
    ("爽快男声", "shuangkuainansheng"),
    ("干练女声", "ganliannvsheng"),
    ("亲和女声", "qinhenvsheng"),
    ("活力女声", "huolinvsheng"),
)
STEPFUN_JSON_SCHEMA_MODELS = frozenset(("step-3.5-flash", "step-3.5-flash-2603"))
STEPFUN_REASONING_MODELS = frozenset(("step-3.5-flash-2603",))


def is_stepfun(config):
    """Recognize bundled and manually-created StepFun profiles."""
    config = config or {}
    return config.get("vendor") == "stepfun" or config.get("provider") == "stepfun"


def image_options(config, all_ratios):
    """Return only request sizes implemented by the selected adapter."""
    if (config or {}).get("provider")=="neko":return list(all_ratios),["1K"]
    if is_stepfun(config):
        return [ratio for ratio in all_ratios if ratio in STEPFUN_IMAGE_RATIOS], ["1K"]
    if (config or {}).get("provider") == "modelscope":
        return list(all_ratios), ["1K"]
    return list(all_ratios), ["1K", "2K", "4K"]


def tts_chunks(text, config=None):
    """StepFun caps each speech request at 1000 characters."""
    return chunk_text(text, 1000 if is_stepfun(config) else 2500)


def stepfun_asr_enabled(config):
    return is_stepfun(config) and bool((config or {}).get("asr_enabled", False))


def project_voice_for_provider(config, voice):
    """Replace only known bundled defaults when the selected provider changes."""
    if is_stepfun(config) and voice in LEGACY_DEFAULT_VOICES:
        return STEPFUN_DEFAULT_VOICE
    return voice


def tts_voice_options(config, saved_voices=()):
    """Return provider-scoped selector rows without mutating the voice store.

    MiniMax and Doubao retain their existing remote/local list behaviour.
    StepFun receives its offline official catalogue plus any account-owned
    aliases or cloned/custom IDs already saved by the user.  Exact IDs are
    deduplicated and a saved local name wins over the bundled display name.
    """
    saved = [dict(item) for item in saved_voices if item.get("voice_id")]
    if (config or {}).get("provider") == "aurastd":
        from .hanghai_voices import voice_options
        return voice_options(saved)
    if not is_stepfun(config):
        return saved
    rows = []
    positions = {}
    for name, voice_id in STEPFUN_OFFICIAL_VOICES:
        positions[voice_id] = len(rows)
        rows.append({"voice_id": voice_id, "name": name, "kind": "官方",
                     "official": True, "default": voice_id == STEPFUN_DEFAULT_VOICE})
    for item in saved:
        voice_id = item["voice_id"]
        if voice_id in positions:
            index = positions[voice_id]
            bundled = rows[index]
            rows[index] = {**bundled, **item, "official": True,
                           "default": bundled["default"], "saved": True}
        else:
            positions[voice_id] = len(rows)
            rows.append({**item, "saved": True})
    return rows


def tts_voice_label(config, item):
    """Human-readable label with an exact voice ID retained as item data."""
    name = item.get("name") or item["voice_id"]
    if not is_stepfun(config):
        kind = str(item.get("kind") or "").strip()
        suffix = "（" + kind + "）" if kind else ""
        return name + suffix + " · " + item["voice_id"]
    tags = []
    if item.get("default"):tags.append("默认")
    elif item.get("official"):tags.append("官方")
    if item.get("saved") and not item.get("official"):tags.append("已保存")
    suffix = "（" + " / ".join(tags) + "）" if tags else ""
    return name + suffix + " · " + item["voice_id"]


def known_tts_voice(config, saved_voices, voice):
    """Whether a voice is known to the selected provider/account locally."""
    return bool(voice) and any(item["voice_id"] == voice for item in tts_voice_options(config, saved_voices))


def validate_tts_voice(config, voice):
    """Stop a known cross-provider voice ID before a paid request is submitted."""
    if is_stepfun(config) and voice in LEGACY_DEFAULT_VOICES:
        raise ValueError("当前音色是原配音平台的默认 ID，不能用于 StepFun；请改用 StepFun 官方或自有音色 ID")


def stepfun_audible_text(text):
    """Remove inline TTS instructions which StepAudio does not pronounce."""
    value = str(text)
    previous = None
    while value != previous:
        previous = value
        value = re.sub(r"\([^()]*\)|（[^（）]*）", "", value)
    return value.strip()


def supports_stepfun_json_schema(config):
    return is_stepfun(config) and (config or {}).get("model") in STEPFUN_JSON_SCHEMA_MODELS


def supports_stepfun_reasoning(config):
    return is_stepfun(config) and (config or {}).get("model") in STEPFUN_REASONING_MODELS


def tts_request_count(text, config=None):
    """Count every paid TTS chunk and each optional per-chunk ASR alignment."""
    count = len(tts_chunks(text, config))
    return count * (2 if stepfun_asr_enabled(config) else 1)


def tts_subtitle_notice(config):
    if not is_stepfun(config):
        return ""
    if stepfun_asr_enabled(config):
        return "StepFun TTS 已开启 ASR 字幕对齐，每个分段会增加 1 次识别请求；识别失败时保留音频，不伪造字幕。"
    return STEPFUN_TTS_SUBTITLE_NOTICE


def storyboard_response_format(config):
    if not supports_stepfun_json_schema(config):
        return None
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "storyboard",
            "strict": True,
            "schema": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 1,
            },
        },
    }


def storyboard_id_response_format(config):
    """Strict schema for the position-safe storyboard boundary protocol."""
    if not supports_stepfun_json_schema(config):
        return None
    return {
        "type":"json_schema",
        "json_schema":{
            "name":"storyboard_boundary_ids",
            "strict":True,
            "schema":{
                "type":"array",
                "items":{"type":"string","pattern":"^B[0-9]{3,}$"},
                "minItems":1,
            },
        },
    }


def title_response_format(config):
    if not supports_stepfun_json_schema(config):
        return None
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "title_template",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "person_name": {"type": "string", "maxLength": 12},
                    "hook_lines": {
                        "type": "array",
                        "items": {"type": "string", "minLength": 1, "maxLength": 24},
                        "minItems": 2,
                        "maxItems": 2,
                    },
                },
                "required": ["person_name", "hook_lines"],
                "additionalProperties": False,
            },
        },
    }


def image_prompts_response_format(config, count):
    if not supports_stepfun_json_schema(config):
        return None
    return {
        "type": "json_schema",
        "json_schema": {
            "name": "image_prompts",
            "strict": True,
            "schema": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id": {"type": "integer"},
                        "desc_prompt": {"type": "string", "minLength": 1},
                    },
                    "required": ["id", "desc_prompt"],
                    "additionalProperties": False,
                },
                "minItems": count,
                "maxItems": count,
            },
        },
    }


def llm_input_variants(config, system_hash, user, response_format=None):
    """Current request identity first, followed by compatible older identities."""
    base = {"system_hash": system_hash, "user": user, "model": config["model"], "config": config["id"]}
    effort = config.get("reasoning_effort") if supports_stepfun_reasoning(config) else None
    variants = []
    for include_format, include_effort in ((True, True), (False, True), (True, False), (False, False)):
        item = dict(base)
        if include_effort and effort is not None:item["reasoning_effort"] = effort
        if include_format and response_format is not None:item["response_format"] = response_format
        if item not in variants:variants.append(item)
    return variants


async def structured_llm(api, config, system, user, scope, response_format):
    """Use strict JSON only for StepFun; preserve every legacy API call shape."""
    if response_format is not None:
        return await api.llm(system, user, scope, response_format=response_format)
    return await api.llm(system, user, scope)
