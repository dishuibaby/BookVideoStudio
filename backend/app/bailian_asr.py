"""Alibaba Cloud Bailian (DashScope) non-real-time ASR client & config helpers."""
from __future__ import annotations

import asyncio
import base64
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import httpx

from .core import Secrets, atomic_json
from .jobs import Cancelled
from .media import audio_duration, executable
from .whisper_asr import extract_audio_for_asr
from whisper_chunked import (
    CHUNK_TARGET_SEC,
    CHUNK_THRESHOLD_SEC,
    _detect_silence_midpoints,
    _offset_cues,
    _plan_chunk_boundaries,
    _slice_wav_chunk,
)

DEFAULT_BAILIAN_BASE_URL = "https://dashscope.aliyuncs.com/api/v1"
DEFAULT_BAILIAN_ASR_MODEL = "qwen-audio-3.1-asr-flash"
BAILIAN_ASR_SECRET_REF = "intake-bailian-asr-key"

_MAX_WAV_BYTES_FOR_DATA_URI = 7 * 1024 * 1024

BAILIAN_ASR_MODELS: tuple[dict[str, Any], ...] = (
    {
        "value": "qwen-audio-3.1-asr-flash",
        "label": "Qwen-Audio 3.1 ASR Flash（短音频同步·推荐）",
        "mode": "sync",
        "protocol": "qwen_audio",
        "supports_local": True,
        "supports_timestamps": True,
    },
    {
        "value": "qwen-audio-3.1-asr-flash-filetrans",
        "label": "Qwen-Audio 3.1 Filetrans（长音频异步·推荐）",
        "mode": "async",
        "protocol": "filetrans_urls",
        "supports_local": False,
        "supports_timestamps": True,
    },
    {
        "value": "qwen-audio-3.0-asr-flash",
        "label": "Qwen-Audio 3.0 ASR Flash（短音频同步）",
        "mode": "sync",
        "protocol": "qwen_audio",
        "supports_local": True,
        "supports_timestamps": True,
    },
    {
        "value": "qwen-audio-3.0-asr-flash-filetrans",
        "label": "Qwen-Audio 3.0 Filetrans（长音频异步）",
        "mode": "async",
        "protocol": "filetrans_urls",
        "supports_local": False,
        "supports_timestamps": True,
    },
    {
        "value": "fun-asr-flash-2026-06-15",
        "label": "Fun-ASR Flash（短音频同步）",
        "mode": "sync",
        "protocol": "qwen_audio",
        "supports_local": True,
        "supports_timestamps": True,
    },
    {
        "value": "fun-asr",
        "label": "Fun-ASR（长音频异步）",
        "mode": "async",
        "protocol": "filetrans_urls",
        "supports_local": False,
        "supports_timestamps": True,
    },
    {
        "value": "qwen3-asr-flash",
        "label": "Qwen3-ASR Flash（短音频纯文本同步）",
        "mode": "sync",
        "protocol": "qwen3_sync",
        "supports_local": True,
        "supports_timestamps": False,
    },
    {
        "value": "qwen3-asr-flash-filetrans",
        "label": "Qwen3-ASR Filetrans（长音频异步）",
        "mode": "async",
        "protocol": "filetrans_url",
        "supports_local": False,
        "supports_timestamps": True,
    },
    {
        "value": "paraformer-v2",
        "label": "Paraformer v2（长音频异步）",
        "mode": "async",
        "protocol": "filetrans_urls",
        "supports_local": False,
        "supports_timestamps": True,
    },
    {
        "value": "paraformer-8k-v2",
        "label": "Paraformer 8k v2（8kHz 长音频异步）",
        "mode": "async",
        "protocol": "filetrans_urls",
        "supports_local": False,
        "supports_timestamps": True,
    },
)

_MODEL_META_MAP = {item["value"]: item for item in BAILIAN_ASR_MODELS}


def normalize_bailian_base_url(value: str | None) -> str:
    raw = str(value or "").strip()
    if not raw:
        return DEFAULT_BAILIAN_BASE_URL
    if "://" not in raw:
        raw = "https://" + raw
    parsed = urlsplit(raw)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("百炼接口地址格式无效，例如 https://dashscope.aliyuncs.com/api/v1")
    clean = raw.rstrip("/")
    if not parsed.path or parsed.path == "/":
        clean += "/api/v1"
    return clean


def bailian_model_meta(model_name: str | None) -> dict[str, Any]:
    name = str(model_name or "").strip() or DEFAULT_BAILIAN_ASR_MODEL
    if name in _MODEL_META_MAP:
        return dict(_MODEL_META_MAP[name])
    lower = name.lower()
    if "filetrans" in lower or lower.startswith("paraformer") or lower == "fun-asr":
        protocol = "filetrans_url" if lower.startswith("qwen3-asr") else "filetrans_urls"
        return {
            "value": name,
            "label": name,
            "mode": "async",
            "protocol": protocol,
            "supports_local": False,
            "supports_timestamps": True,
        }
    if lower.startswith("qwen3-asr"):
        return {
            "value": name,
            "label": name,
            "mode": "sync",
            "protocol": "qwen3_sync",
            "supports_local": True,
            "supports_timestamps": False,
        }
    return {
        "value": name,
        "label": name,
        "mode": "sync",
        "protocol": "qwen_audio",
        "supports_local": True,
        "supports_timestamps": True,
    }


def get_bailian_asr_config(store) -> dict[str, str]:
    api_key = Secrets.get(BAILIAN_ASR_SECRET_REF) or ""
    raw_base = store.setting("bailian_asr_base_url", DEFAULT_BAILIAN_BASE_URL)
    try:
        base_url = normalize_bailian_base_url(raw_base)
    except ValueError:
        base_url = DEFAULT_BAILIAN_BASE_URL
    model = str(store.setting("bailian_asr_model", DEFAULT_BAILIAN_ASR_MODEL) or "").strip() or DEFAULT_BAILIAN_ASR_MODEL
    return {
        "api_key": api_key,
        "base_url": base_url,
        "model": model,
    }


def save_bailian_asr_config(
    store,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> None:
    if base_url is not None:
        cleaned_url = normalize_bailian_base_url(base_url)
        store.set_setting("bailian_asr_base_url", cleaned_url)
    if model is not None:
        cleaned_model = str(model).strip() or DEFAULT_BAILIAN_ASR_MODEL
        store.set_setting("bailian_asr_model", cleaned_model)
    if api_key is not None and str(api_key).strip():
        Secrets.set(BAILIAN_ASR_SECRET_REF, str(api_key).strip())


def _encode_audio_data_uri(audio_path: Path, td_path: Path) -> tuple[str, str]:
    """Return (data_uri, format_name) suitable for Bailian sync ASR."""
    raw_size = audio_path.stat().st_size
    if audio_path.suffix.lower() == ".wav" and raw_size <= _MAX_WAV_BYTES_FOR_DATA_URI:
        b64 = base64.b64encode(audio_path.read_bytes()).decode("ascii")
        return f"data:audio/wav;base64,{b64}", "wav"

    mp3_path = td_path / f"{audio_path.stem}.mp3"
    cmd = [
        executable("ffmpeg"),
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-b:a",
        "64k",
        str(mp3_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if proc.returncode != 0 or not mp3_path.is_file():
        if raw_size <= _MAX_WAV_BYTES_FOR_DATA_URI:
            mime = "audio/mpeg" if audio_path.suffix.lower() == ".mp3" else "audio/wav"
            fmt = "mp3" if mime == "audio/mpeg" else "wav"
            b64 = base64.b64encode(audio_path.read_bytes()).decode("ascii")
            return f"data:{mime};base64,{b64}", fmt
        raise ValueError(f"百炼音频转码压缩失败：{proc.stderr[:240]}")
    b64 = base64.b64encode(mp3_path.read_bytes()).decode("ascii")
    return f"data:audio/mpeg;base64,{b64}", "mp3"


def _extract_error_message(resp: httpx.Response, data: Any = None) -> str:
    if isinstance(data, dict) and data.get("message"):
        code = data.get("code") or resp.status_code
        return f"（{code}）{data['message']}"
    return f"（HTTP {resp.status_code}）{resp.text[:240]}"


def _parse_qwen_audio_sentences(
    sentences: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], str]:
    parsed_segments: list[dict[str, Any]] = []
    parsed_words: list[dict[str, Any]] = []
    texts: list[str] = []
    for sent in sentences:
        if not isinstance(sent, dict):
            continue
        s_txt = str(sent.get("text") or "").strip()
        if s_txt:
            texts.append(s_txt)
        try:
            st_ms = int(sent.get("begin_time") or 0)
        except (TypeError, ValueError):
            st_ms = 0
        try:
            ed_ms = int(sent.get("end_time") or 0)
        except (TypeError, ValueError):
            ed_ms = st_ms
        st_us = max(0, st_ms * 1000)
        ed_us = max(st_us + 40_000, ed_ms * 1000)
        if s_txt:
            parsed_segments.append({"text": s_txt, "start_us": st_us, "end_us": ed_us})
        for w in sent.get("words") or []:
            if not isinstance(w, dict):
                continue
            # Keep only word text without punctuation so _words_to_char_timeline maps chars cleanly.
            w_txt = str(w.get("text") or "")
            if not w_txt.strip():
                continue
            try:
                wst_ms = int(w.get("begin_time") or 0)
            except (TypeError, ValueError):
                wst_ms = st_ms
            try:
                wed_ms = int(w.get("end_time") or 0)
            except (TypeError, ValueError):
                wed_ms = wst_ms
            wst_us = max(0, wst_ms * 1000)
            wed_us = max(wst_us + 20_000, wed_ms * 1000)
            parsed_words.append({"word": w_txt, "start_us": wst_us, "end_us": wed_us})
    return parsed_segments, parsed_words, "".join(texts).strip()


def _parse_qwen3_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "".join(parts).strip()
    return ""


async def transcribe_bailian_sync_chunk(
    audio_source: str | Path,
    *,
    api_key: str,
    base_url: str = DEFAULT_BAILIAN_BASE_URL,
    model: str = DEFAULT_BAILIAN_ASR_MODEL,
    language: str = "zh",
    duration_us: int = 0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    if not api_key:
        raise ValueError("请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")
    meta = bailian_model_meta(model)
    if meta["mode"] != "sync":
        raise ValueError(f"百炼模型 {model} 仅支持公网音频 URL 异步转写，本地音频请选择 qwen-audio-3.1-asr-flash 或其他同步模型")

    clean_base = normalize_bailian_base_url(base_url)
    endpoint = f"{clean_base}/services/aigc/multimodal-generation/generation"

    with tempfile.TemporaryDirectory(prefix="bv_bailian_") as td:
        if isinstance(audio_source, Path) or (
            isinstance(audio_source, str) and not audio_source.startswith(("http://", "https://", "data:"))
        ):
            src_path = Path(audio_source)
            data_uri, fmt = await asyncio.to_thread(_encode_audio_data_uri, src_path, Path(td))
            audio_input = data_uri
        else:
            audio_input = str(audio_source)
            fmt = Path(urlsplit(audio_input).path).suffix.lower().lstrip(".") or "wav"

    headers: dict[str, str] = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    lang = (language or "").strip()
    if meta["protocol"] == "qwen3_sync":
        asr_opts: dict[str, Any] = {"enable_itn": False}
        if lang and lang != "auto":
            asr_opts["language"] = lang
        body: dict[str, Any] = {
            "model": meta["value"],
            "input": {"messages": [{"role": "user", "content": [{"audio": audio_input}]}]},
            "parameters": {"asr_options": asr_opts},
        }
    else:
        headers["X-DashScope-SSE"] = "disable"
        params: dict[str, Any] = {"format": fmt, "sample_rate": "16000"}
        if lang and lang != "auto":
            params["language_hints"] = [lang]
        body = {
            "model": meta["value"],
            "input": {
                "messages": [{
                    "role": "user",
                    "content": [{"type": "input_audio", "input_audio": {"data": audio_input}}],
                }],
            },
            "parameters": params,
        }

    client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(180.0, connect=20.0)}
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        resp = await client.post(endpoint, json=body, headers=headers)

    try:
        data = resp.json()
    except Exception:
        data = None

    if resp.status_code in (401, 403):
        raise ValueError(f"阿里云百炼 API Key 无效或无该模型权限{_extract_error_message(resp, data)}")
    if resp.status_code >= 400 or (isinstance(data, dict) and data.get("code") and not data.get("output")):
        raise ValueError(f"阿里云百炼语音识别失败{_extract_error_message(resp, data)}")
    if not isinstance(data, dict):
        raise ValueError("阿里云百炼返回数据格式无效")

    output = data.get("output") if isinstance(data.get("output"), dict) else {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}

    if meta["protocol"] == "qwen3_sync":
        choices = output.get("choices") or []
        msg = choices[0].get("message", {}) if choices and isinstance(choices[0], dict) else {}
        text = _parse_qwen3_content(msg.get("content"))
        if not text:
            raise ValueError("未识别出有效语音内容，请检查音频是否静音或损坏")
        est_dur_us = duration_us or max(1_000_000, int(usage.get("duration") or 0) * 1_000_000)
        return {
            "text": text,
            "words": [],
            "segments": [{"text": text, "start_us": 0, "end_us": est_dur_us}],
            "duration_us": est_dur_us,
            "model": meta["value"],
            "usage": usage,
        }

    sentences_raw: list[dict[str, Any]] = []
    if isinstance(output.get("sentences"), list) and output["sentences"]:
        sentences_raw = output["sentences"]
    elif isinstance(output.get("sentence"), dict):
        sentences_raw = [output["sentence"]]

    segments, words, joined_text = _parse_qwen_audio_sentences(sentences_raw)
    full_text = str(output.get("text") or "").strip() or joined_text
    if not full_text and words:
        full_text = "".join(w["word"] for w in words).strip()
    if not full_text:
        raise ValueError("未识别出有效语音内容，请检查音频是否静音或损坏")

    est_dur_us = duration_us or (
        segments[-1]["end_us"] if segments else max(1_000_000, int(usage.get("duration") or 0) * 1_000_000)
    )
    return {
        "text": full_text,
        "words": words,
        "segments": segments,
        "duration_us": est_dur_us,
        "model": meta["value"],
        "usage": usage,
    }


def _merge_usage(acc: dict[str, int], part: dict[str, Any] | None) -> None:
    if not isinstance(part, dict):
        return
    for key in ("duration", "input_tokens", "output_tokens", "total_tokens"):
        val = part.get(key)
        if isinstance(val, (int, float)) and not isinstance(val, bool):
            acc[key] = acc.get(key, 0) + int(val)


async def transcribe_bailian_local_file(
    store,
    src_path: str | Path,
    *,
    model: str = "",
    language: str = "zh",
    token: Any = None,
    progress: Callable[[str], None] | None = None,
    step_cb: Callable[[int, int, str], None] | None = None,
    require_timestamps: bool = False,
    chunk_threshold_sec: float = CHUNK_THRESHOLD_SEC,
    chunk_target_sec: float = CHUNK_TARGET_SEC,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Transcribe a local audio/video file via Bailian sync ASR with silence-aware chunking."""
    def _emit(stage: int, pct: int, msg: str) -> None:
        if progress:
            progress(msg)
        if step_cb:
            step_cb(stage, pct, msg)

    cfg = get_bailian_asr_config(store)
    if not cfg["api_key"]:
        raise ValueError("请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")
    effective_model = (model or "").strip() or cfg["model"]
    meta = bailian_model_meta(effective_model)
    if not meta["supports_local"]:
        raise ValueError(
            f"百炼模型 {effective_model} 仅支持公网音频 URL 异步转写，本地音频请选择 qwen-audio-3.1-asr-flash 或其他同步模型"
        )
    if require_timestamps and not meta["supports_timestamps"]:
        raise ValueError(
            f"百炼模型 {effective_model} 不返回词级时间戳，字幕识别/对齐请选择 qwen-audio-3.1-asr-flash、qwen-audio-3.0-asr-flash 或 fun-asr-flash-2026-06-15"
        )

    src = Path(src_path)
    if not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    if token:
        token.check()

    _emit(0, 6, f"① 正在提取 16kHz 音轨：{src.name}…")
    with tempfile.TemporaryDirectory(prefix="bv_bailian_chunked_") as td:
        td_path = Path(td)
        full_wav = td_path / "full_16k.wav"
        await asyncio.to_thread(extract_audio_for_asr, src, full_wav)
        total_dur_us = await asyncio.to_thread(audio_duration, full_wav)
        total_sec = total_dur_us / 1_000_000.0
        if token:
            token.check()

        if total_sec <= chunk_threshold_sec:
            dur_fmt = f"{int(total_sec // 60):02d}:{total_sec % 60:05.2f}"
            _emit(1, 24, f"② 音轨已就绪（时长 {dur_fmt}），正在调用百炼 ({effective_model}) 识别语音…")
            res = await transcribe_bailian_sync_chunk(
                full_wav,
                api_key=cfg["api_key"],
                base_url=cfg["base_url"],
                model=effective_model,
                language=language,
                duration_us=total_dur_us,
                transport=transport,
            )
            if token:
                token.check()
            _emit(2, 84, "③ 百炼识别完成，正在处理结果…")
            return {
                **res,
                "duration_us": total_dur_us,
                "provider": "bailian-asr",
                "chunked": False,
                "chunk_count": 1,
            }

        dur_fmt = f"{int(total_sec // 60):02d}:{total_sec % 60:05.2f}"
        _emit(1, 14, f"② 音频较长（{dur_fmt}），正在按静音停顿切片以适配百炼单次 5 分钟上限…")
        silences = await asyncio.to_thread(_detect_silence_midpoints, full_wav)
        plan = _plan_chunk_boundaries(total_sec, silences, target_sec=chunk_target_sec)
        total_chunks = len(plan)

        merged_words: list[dict[str, Any]] = []
        merged_segments: list[dict[str, Any]] = []
        merged_texts: list[str] = []
        total_usage: dict[str, int] = {}

        for idx, (start_s, end_s) in enumerate(plan):
            if token:
                token.check()
            chunk_wav = td_path / f"chunk_{idx:03d}.wav"
            offset_us, chunk_end_us = await asyncio.to_thread(_slice_wav_chunk, full_wav, start_s, end_s, chunk_wav)
            pct = 18 + round((idx / max(1, total_chunks)) * 64)
            _emit(
                1,
                pct,
                f"② 正在调用百炼 ({effective_model}) 识别第 {idx + 1}/{total_chunks} 段（{int(start_s // 60):02d}:{int(start_s % 60):02d}–{int(end_s // 60):02d}:{int(end_s % 60):02d}）…",
            )

            chunk_res = None
            last_err: Exception | None = None
            for attempt in range(2):
                if token:
                    token.check()
                try:
                    chunk_res = await transcribe_bailian_sync_chunk(
                        chunk_wav,
                        api_key=cfg["api_key"],
                        base_url=cfg["base_url"],
                        model=effective_model,
                        language=language,
                        duration_us=chunk_end_us - offset_us,
                        transport=transport,
                    )
                    break
                except Cancelled:
                    raise
                except ValueError as ve:
                    if "未识别出有效语音内容" in str(ve):
                        chunk_res = {"text": "", "words": [], "segments": [], "usage": {}}
                        break
                    last_err = ve
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                except Exception as exc:
                    last_err = exc
                    if attempt == 0:
                        await asyncio.sleep(1.0)

            if chunk_res is None:
                raise ValueError(f"百炼第 {idx + 1}/{total_chunks} 段语音识别失败：{last_err}") from last_err

            c_text = str(chunk_res.get("text") or "").strip()
            if c_text:
                merged_texts.append(c_text)
            merged_words.extend(_offset_cues(chunk_res.get("words") or (), "word", offset_us, chunk_end_us, 20_000))
            merged_segments.extend(_offset_cues(chunk_res.get("segments") or (), "text", offset_us, chunk_end_us, 40_000))
            _merge_usage(total_usage, chunk_res.get("usage"))

        full_text = "\n\n".join(merged_texts).strip()
        if not full_text:
            raise ValueError("未识别出有效语音内容，请检查音频是否静音或损坏")

        _emit(2, 86, f"③ 百炼全部分段识别完成（共 {total_chunks} 段，已合并时间戳）")
        return {
            "text": full_text,
            "words": merged_words,
            "segments": merged_segments,
            "duration_us": total_dur_us,
            "model": effective_model,
            "provider": "bailian-asr",
            "usage": total_usage,
            "chunked": True,
            "chunk_count": total_chunks,
        }


def _parse_filetrans_json(transcript_data: dict[str, Any]) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], int]:
    transcripts = transcript_data.get("transcripts") if isinstance(transcript_data.get("transcripts"), list) else []
    texts: list[str] = []
    all_segments: list[dict[str, Any]] = []
    all_words: list[dict[str, Any]] = []
    for channel in transcripts:
        if not isinstance(channel, dict):
            continue
        c_text = str(channel.get("text") or "").strip()
        segs, words, s_joined = _parse_qwen_audio_sentences(channel.get("sentences") or [])
        all_segments.extend(segs)
        all_words.extend(words)
        if c_text:
            texts.append(c_text)
        elif s_joined:
            texts.append(s_joined)
    full_text = "\n".join(texts).strip()
    if not full_text and all_words:
        full_text = "".join(w["word"] for w in all_words).strip()

    props = transcript_data.get("properties") if isinstance(transcript_data.get("properties"), dict) else {}
    orig_ms = props.get("original_duration_in_milliseconds")
    dur_us = int(orig_ms) * 1000 if isinstance(orig_ms, (int, float)) and orig_ms > 0 else 0
    if not dur_us and all_segments:
        dur_us = all_segments[-1]["end_us"]
    return full_text, all_segments, all_words, dur_us


async def transcribe_bailian_filetrans(
    store,
    media_url: str,
    token: Any,
    progress: Callable[[str], None],
    *,
    model: str = "",
    language: str = "zh",
    project_dir: Path | None = None,
    project_id: str = "",
    poll_interval_sec: float = 2.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Transcribe a public media URL asynchronously via Bailian Filetrans API."""
    cfg = get_bailian_asr_config(store)
    if not cfg["api_key"]:
        raise ValueError("请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")
    url = (media_url or "").strip()
    if not url:
        raise ValueError("缺少可供百炼语音识别的音视频 URL")
    effective_model = (model or "").strip() or cfg["model"]
    meta = bailian_model_meta(effective_model)
    if token:
        token.check()

    state_file = (project_dir / "source" / "bailian_asr_state.json") if project_dir else None
    task_id = ""
    attempt_id = ""
    if state_file and state_file.is_file():
        try:
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            if saved.get("media_url") == url and saved.get("model") == effective_model and saved.get("task_id"):
                if saved.get("text"):
                    progress("已复用本项目上次百炼识别结果…")
                    return saved
                task_id = str(saved["task_id"])
                attempt_id = str(saved.get("attempt_id") or "")
        except Exception:
            task_id = ""

    clean_base = cfg["base_url"]
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    client_kwargs: dict[str, Any] = {"timeout": httpx.Timeout(60.0, connect=20.0), "follow_redirects": True}
    if transport is not None:
        client_kwargs["transport"] = transport

    async with httpx.AsyncClient(**client_kwargs) as client:
        if not task_id:
            submit_url = f"{clean_base}/services/audio/asr/transcription"
            lang = (language or "").strip()
            if meta["protocol"] == "filetrans_url":
                params: dict[str, Any] = {"channel_id": [0], "enable_itn": False, "enable_words": True}
                if lang and lang != "auto":
                    params["language"] = lang
                payload: dict[str, Any] = {
                    "model": effective_model,
                    "input": {"file_url": url},
                    "parameters": params,
                }
            else:
                params = {}
                if lang and lang != "auto":
                    params["language_hints"] = [lang]
                payload = {
                    "model": effective_model,
                    "input": {"file_urls": [url]},
                    "parameters": params,
                }
            progress(f"正在提交百炼异步语音识别任务（{effective_model}）…")
            if project_id:
                attempt_id = store.attempt(
                    "asr",
                    f"{project_id}/intake-asr",
                    {"model": effective_model},
                    "bailian-asr",
                )
            try:
                resp = await client.post(
                    submit_url,
                    json=payload,
                    headers={**headers, "X-DashScope-Async": "enable"},
                )
            except (httpx.TimeoutException, httpx.NetworkError, asyncio.CancelledError):
                if attempt_id:
                    store.update_attempt(attempt_id, "uncertain")
                raise

            try:
                sdata = resp.json()
            except Exception:
                sdata = {}
            if resp.status_code in (401, 403):
                if attempt_id:
                    store.update_attempt(attempt_id, "failed")
                raise ValueError(f"阿里云百炼 API Key 无效或无该模型权限{_extract_error_message(resp, sdata)}")
            output = sdata.get("output") if isinstance(sdata, dict) and isinstance(sdata.get("output"), dict) else {}
            task_id = str(output.get("task_id") or "").strip()
            if resp.status_code >= 400 or not task_id:
                if attempt_id:
                    store.update_attempt(attempt_id, "uncertain" if resp.status_code >= 500 else "failed")
                raise ValueError(f"百炼异步任务提交失败{_extract_error_message(resp, sdata)}")
            if attempt_id:
                store.update_attempt(attempt_id, "waiting_remote", remote_id=task_id)
            if state_file:
                state_file.parent.mkdir(parents=True, exist_ok=True)
                atomic_json(state_file, {
                    "media_url": url,
                    "model": effective_model,
                    "task_id": task_id,
                    "attempt_id": attempt_id,
                })

        query_url = f"{clean_base}/tasks/{task_id}"
        for attempt in range(180):
            if token:
                token.check()
            if attempt > 0:
                await asyncio.sleep(poll_interval_sec)
            if token:
                token.check()
            progress(f"百炼云端语音识别中…（第 {attempt + 1} 次查询）")
            qresp = await client.get(query_url, headers=headers)
            try:
                qdata = qresp.json()
            except Exception:
                qdata = {}
            if qresp.status_code >= 500:
                continue
            if qresp.status_code >= 400:
                if attempt_id:
                    store.update_attempt(attempt_id, "failed", remote_id=task_id)
                raise ValueError(f"百炼任务查询失败{_extract_error_message(qresp, qdata)}")

            qout = qdata.get("output") if isinstance(qdata, dict) and isinstance(qdata.get("output"), dict) else {}
            t_status = str(qout.get("task_status") or "").upper()
            if t_status in ("PENDING", "RUNNING", ""):
                continue
            if t_status in ("FAILED", "CANCELED"):
                if attempt_id:
                    store.update_attempt(attempt_id, "failed", remote_id=task_id)
                err_code = str(qout.get("code") or "")
                err_msg = str(qout.get("message") or qout.get("task_status") or "")
                combined = f"{err_code} {err_msg}".upper()
                if any(k in combined for k in ("403", "FORBIDDEN", "DOWNLOAD", "FILE_403")):
                    raise ValueError(
                        f"阿里云服务端无法直接拉取该视频链接（{err_code or err_msg}，可能有防盗链），建议改选 qwen-audio-3.1-asr-flash（自动本地下载后识别）"
                    )
                raise ValueError(f"百炼语音识别失败（{err_code or t_status}）：{err_msg[:240]}")

            if t_status == "SUCCEEDED":
                results = qout.get("results") if isinstance(qout.get("results"), list) else []
                first = results[0] if results and isinstance(results[0], dict) else (
                    qout.get("result") if isinstance(qout.get("result"), dict) else {}
                )
                sub_status = str(first.get("subtask_status") or "").upper()
                if sub_status and sub_status != "SUCCEEDED":
                    if attempt_id:
                        store.update_attempt(attempt_id, "failed", remote_id=task_id)
                    sub_code = str(first.get("code") or "")
                    sub_msg = str(first.get("message") or sub_status)
                    if any(k in f"{sub_code} {sub_msg}".upper() for k in ("403", "FORBIDDEN", "DOWNLOAD")):
                        raise ValueError(
                            f"阿里云服务端无法直接拉取该视频链接（{sub_code or sub_msg}），建议改选 qwen-audio-3.1-asr-flash（自动本地下载后识别）"
                        )
                    raise ValueError(f"百炼转写子任务失败（{sub_code or sub_status}）：{sub_msg[:240]}")

                trans_url = str(first.get("transcription_url") or "").strip()
                if not trans_url:
                    if attempt_id:
                        store.update_attempt(attempt_id, "failed", remote_id=task_id)
                    raise ValueError("百炼任务已完成，但未返回转写结果下载链接")

                dl_resp = await client.get(trans_url)
                if dl_resp.status_code >= 400:
                    raise ValueError(f"下载百炼转写结果失败（HTTP {dl_resp.status_code}）")
                transcript_json = dl_resp.json()
                text, segments, words, dur_us = _parse_filetrans_json(transcript_json)
                usage = qdata.get("usage") if isinstance(qdata.get("usage"), dict) else {}
                if not dur_us and isinstance(usage.get("duration"), (int, float)):
                    dur_us = int(usage["duration"]) * 1_000_000
                if attempt_id:
                    billing = {"duration_us": dur_us} if dur_us > 0 else {}
                    store.update_attempt(
                        attempt_id,
                        "succeeded",
                        remote_id=task_id,
                        usage=usage or None,
                        billing_usage=billing or None,
                    )
                if not text:
                    raise ValueError("百炼语音识别完成，但返回文本为空")
                out = {
                    "media_url": url,
                    "model": effective_model,
                    "task_id": task_id,
                    "text": text,
                    "segments": segments,
                    "words": words,
                    "duration_us": dur_us,
                    "usage": usage,
                    "attempt_id": attempt_id,
                }
                if state_file:
                    atomic_json(state_file, out)
                return out

        raise ValueError("百炼语音识别等待超时，下次可重试查询同一任务")
