from __future__ import annotations

import asyncio
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Callable

from app.jobs import Cancelled
from app.media import audio_duration, executable
from app.whisper_asr import (
    DEFAULT_WHISPER_MODEL,
    DEFAULT_WHISPER_TRANSCRIPTION_PATH,
    DEFAULT_WHISPER_URL,
    extract_audio_for_asr,
    transcribe_local_whisper,
)

CHUNK_THRESHOLD_SEC = 210.0  # > 3.5 min triggers smart chunking
CHUNK_TARGET_SEC = 180.0     # ~3 min per chunk
SILENCE_WINDOW_SEC = 22.0    # search +/- 22s around target boundary for natural pause


def _detect_silence_midpoints(wav_path: Path) -> list[float]:
    """Return sorted midpoint timestamps (seconds) of silence intervals >= 0.25s."""
    cmd = [
        executable("ffmpeg"),
        "-nostdin",
        "-hide_banner",
        "-i",
        str(wav_path),
        "-af",
        "silencedetect=noise=-35dB:d=0.25",
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    except Exception:
        return []
    mids: list[float] = []
    cur_start: float | None = None
    for line in (res.stderr or "").splitlines():
        ms = re.search(r"silence_start:\s*([0-9.]+)", line)
        if ms:
            try:
                cur_start = float(ms.group(1))
            except ValueError:
                cur_start = None
            continue
        me = re.search(r"silence_end:\s*([0-9.]+)", line)
        if me and cur_start is not None:
            try:
                end_v = float(me.group(1))
                if end_v >= cur_start:
                    mids.append((cur_start + end_v) * 0.5)
            except ValueError:
                pass
            cur_start = None
    return sorted(mids)


def _plan_chunk_boundaries(total_sec: float, silences: list[float], target_sec: float = CHUNK_TARGET_SEC) -> list[tuple[float, float]]:
    """Plan non-overlapping [start_s, end_s] chunks preferring silence midpoints near target_sec."""
    if total_sec <= target_sec:
        return [(0.0, total_sec)]
    chunks: list[tuple[float, float]] = []
    cursor = 0.0
    while cursor < total_sec - 0.1:
        remaining = total_sec - cursor
        if cursor and remaining <= target_sec + 35.0:
            chunks.append((cursor, total_sec))
            break
        ideal = cursor + target_sec
        lo = max(cursor + 45.0, ideal - SILENCE_WINDOW_SEC)
        hi = min(total_sec - 25.0, ideal + SILENCE_WINDOW_SEC)
        candidates = [s for s in silences if lo <= s <= hi]
        cut = min(candidates, key=lambda s: abs(s - ideal)) if candidates else ideal
        chunks.append((cursor, cut))
        cursor = cut
    return chunks


def _offset_cues(cues, field, offset_us, end_us, minimum_us):
    for cue in cues:
        start = max(offset_us, int(cue["start_us"]) + offset_us)
        end = min(end_us, max(start + minimum_us, int(cue["end_us"]) + offset_us))
        if end > start:
            yield {field: cue[field], "start_us": start, "end_us": end}


def _slice_wav_chunk(src_wav: Path, start_s: float, end_s: float, out_wav: Path) -> tuple[int, int]:
    with wave.open(str(src_wav), "rb") as source, wave.open(str(out_wav), "wb") as dest:
        rate = source.getframerate()
        start = round(start_s * rate)
        end = min(source.getnframes(), round(end_s * rate))
        source.setpos(start)
        dest.setparams(source.getparams())
        for frame in range(start, end, rate * 10):
            dest.writeframesraw(source.readframes(min(end - frame, rate * 10)))
    return round(start * 1_000_000 / rate), round(end * 1_000_000 / rate)


async def transcribe_local_whisper_chunked(
    src_path: str | Path,
    *,
    base_url: str = DEFAULT_WHISPER_URL,
    transcription_path: str = DEFAULT_WHISPER_TRANSCRIPTION_PATH,
    model: str = DEFAULT_WHISPER_MODEL,
    language: str = "zh",
    token: Any = None,
    progress: Callable[[str], None] | None = None,
    step_cb: Callable[[int, int, str], None] | None = None,
    chunk_threshold_sec: float = CHUNK_THRESHOLD_SEC,
    chunk_target_sec: float = CHUNK_TARGET_SEC,
) -> dict[str, Any]:
    """Local Whisper transcription with automatic silence-aware chunking for long audio."""
    def _emit(stage: int, pct: int, msg: str) -> None:
        if progress:
            progress(msg)
        if step_cb:
            step_cb(stage, pct, msg)

    src = Path(src_path)
    if not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    if token:
        token.check()

    _emit(0, 6, f"① 正在提取 16kHz 音轨：{src.name}…")
    with tempfile.TemporaryDirectory(prefix="bv_asr_chunked_") as td:
        td_path = Path(td)
        full_wav = td_path / "full_16k.wav"
        await asyncio.to_thread(extract_audio_for_asr, src, full_wav)
        total_dur_us = await asyncio.to_thread(audio_duration, full_wav)
        total_sec = total_dur_us / 1_000_000.0
        if token:
            token.check()

        # Short audio: call directly without chunking overhead
        if total_sec <= chunk_threshold_sec:
            return await transcribe_local_whisper(
                full_wav,
                base_url=base_url,
                transcription_path=transcription_path,
                model=model,
                language=language,
                token=token,
                progress=progress,
                step_cb=step_cb,
                prepared_duration_us=total_dur_us,
            )

        dur_fmt = f"{int(total_sec // 60):02d}:{total_sec % 60:05.2f}"
        _emit(1, 14, f"② 音频较长（{dur_fmt}），正在按静音停顿智能切片以防长音频识别出错…")
        silences = await asyncio.to_thread(_detect_silence_midpoints, full_wav)
        plan = _plan_chunk_boundaries(total_sec, silences, target_sec=chunk_target_sec)
        total_chunks = len(plan)

        merged_words: list[dict[str, Any]] = []
        merged_segments: list[dict[str, Any]] = []
        merged_texts: list[str] = []

        for idx, (start_s, end_s) in enumerate(plan):
            if token:
                token.check()
            chunk_wav = td_path / f"chunk_{idx:03d}.wav"
            offset_us, chunk_end_us = await asyncio.to_thread(_slice_wav_chunk, full_wav, start_s, end_s, chunk_wav)
            pct = 18 + round((idx / max(1, total_chunks)) * 64)
            _emit(
                1,
                pct,
                f"② 正在分段识别第 {idx + 1}/{total_chunks} 段（{int(start_s // 60):02d}:{int(start_s % 60):02d}–{int(end_s // 60):02d}:{int(end_s % 60):02d}）…",
            )

            chunk_res = None
            last_err: Exception | None = None
            for attempt in range(2):
                if token:
                    token.check()
                try:
                    chunk_res = await transcribe_local_whisper(
                        chunk_wav,
                        base_url=base_url,
                        transcription_path=transcription_path,
                        model=model,
                        language=language,
                        token=token,
                        prepared_duration_us=chunk_end_us - offset_us,
                    )
                    break
                except Cancelled:
                    raise
                except ValueError as ve:
                    # Pure silence chunk returns "未识别出有效语音内容" -> skip gracefully
                    if "未识别出有效语音内容" in str(ve):
                        chunk_res = {"text": "", "words": [], "segments": []}
                        break
                    last_err = ve
                    if attempt == 0:
                        await asyncio.sleep(1.0)
                except Exception as exc:
                    last_err = exc
                    if attempt == 0:
                        await asyncio.sleep(1.0)
            if chunk_res is None:
                raise ValueError(f"第 {idx + 1}/{total_chunks} 段语音识别失败：{last_err}") from last_err

            c_text = str(chunk_res.get("text") or "").strip()
            if c_text:
                merged_texts.append(c_text)
            merged_words.extend(_offset_cues(chunk_res.get("words") or (), "word", offset_us, chunk_end_us, 20_000))
            merged_segments.extend(_offset_cues(chunk_res.get("segments") or (), "text", offset_us, chunk_end_us, 40_000))

        full_text = "\n\n".join(merged_texts).strip()
        if not full_text:
            raise ValueError("未识别出有效语音内容，请检查音频是否静音或损坏")

        _emit(2, 86, f"③ 全部分段识别完成（共 {total_chunks} 段，已无缝合并时间戳）")
        return {
            "text": full_text,
            "words": merged_words,
            "segments": merged_segments,
            "duration_us": total_dur_us,
            "model": model,
            "chunked": True,
            "chunk_count": total_chunks,
        }
