from __future__ import annotations
import asyncio, copy, difflib, json, re, tempfile
from contextlib import nullcontext
from pathlib import Path
import httpx
from .core import Shot, uid, now, digest, normal_text
from .media import executable, process, audio_duration
from .subtitle_style import split_caption_text

DEFAULT_WHISPER_URL = "http://127.0.0.1:8000"
DEFAULT_WHISPER_MODEL = "Systran/faster-whisper-large-v3"
DEFAULT_WHISPER_TRANSCRIPTION_PATH = "/v1/audio/transcriptions"
DEFAULT_WHISPER_MODELS_PATH = "/v1/models"
WHISPER_MODEL_PRESETS = (
    ("large-v3（最高精度 · 推荐）", "Systran/faster-whisper-large-v3"),
    ("large-v3-turbo（极速高精度）", "deepdml/faster-whisper-large-v3-turbo-ct2"),
    ("medium（轻量快速）", "Systran/faster-whisper-medium"),
)


def _norm_base_url(url: str) -> str:
    u = str(url or DEFAULT_WHISPER_URL).strip().rstrip("/")
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    return u


def _clean_chars(text: str) -> str:
    return re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", str(text or "")).lower()


async def check_whisper_server(base_url: str = DEFAULT_WHISPER_URL, models_path: str = DEFAULT_WHISPER_MODELS_PATH) -> dict:
    base = _norm_base_url(base_url)
    def _sync_check():
        with httpx.Client(timeout=8.0, trust_env=False) as client:
            try:
                r = client.get(f"{base}/health")
                health_ok = r.status_code == 200
            except Exception as e:
                raise ValueError(f"无法连接本地 Whisper 服务（{base}）：{e}") from e
            models = []
            try:
                mr = client.get(f"{base}{models_path}")
                if mr.status_code == 200:
                    data = mr.json()
                    models = [str(m.get("id", "")) for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
            except Exception:
                pass
            return {"ok": health_ok or bool(models), "url": base, "models": models}
    return await asyncio.to_thread(_sync_check)


def extract_audio_for_asr(src_path: str | Path, out_wav: str | Path) -> Path:
    src = Path(src_path)
    out = Path(out_wav)
    if not src.is_file():
        raise ValueError(f"音频/视频文件不存在：{src}")
    out.parent.mkdir(parents=True, exist_ok=True)
    process([
        executable("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
        "-i", str(src), "-map", "0:a:0", "-vn",
        "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(out),
    ])
    return out


def slice_audio_to_wav(src_path: str | Path, start_us: int, end_us: int, out_wav: str | Path) -> tuple[Path, int]:
    src = Path(src_path)
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    start_s = max(0.0, start_us / 1_000_000.0)
    dur_s = max(0.08, (end_us - start_us) / 1_000_000.0)
    process([
        executable("ffmpeg"), "-nostdin", "-hide_banner", "-v", "error", "-y",
        "-ss", f"{start_s:.6f}", "-i", str(src),
        "-t", f"{dur_s:.6f}", "-map", "0:a:0", "-vn",
        "-ar", "32000", "-ac", "1", "-c:a", "pcm_s16le", str(out),
    ])
    actual_us = audio_duration(out)
    return out, actual_us


async def transcribe_local_whisper(
    src_path: str | Path,
    *,
    base_url: str = DEFAULT_WHISPER_URL,
    transcription_path: str = DEFAULT_WHISPER_TRANSCRIPTION_PATH,
    model: str = DEFAULT_WHISPER_MODEL,
    language: str = "zh",
    token=None,
    progress=None,
    step_cb=None,
    prepared_duration_us: int | None = None,
) -> dict:
    def _emit(stage: int, pct: int, msg: str):
        if progress:
            progress(msg)
        if step_cb:
            step_cb(stage, pct, msg)

    base = _norm_base_url(base_url)
    src = Path(src_path)
    if not src.is_file():
        raise ValueError(f"文件不存在：{src}")
    if token:
        token.check()

    # Chunked transcription provides already normalized, duration-checked PCM.
    temporary = tempfile.TemporaryDirectory(prefix="bv_asr_") if prepared_duration_us is None else nullcontext()
    with temporary as td:
        wav_path, total_dur_us = src, prepared_duration_us
        if td is not None:
            _emit(0, 6, f"① 正在提取 16kHz 音轨：{src.name}…")
            wav_path = Path(td) / "asr_input.wav"
            await asyncio.to_thread(extract_audio_for_asr, src, wav_path)
            total_dur_us = await asyncio.to_thread(audio_duration, wav_path)
        dur_sec = total_dur_us / 1_000_000.0
        dur_fmt = f"{int(dur_sec//60):02d}:{dur_sec%60:05.2f}"
        if token:
            token.check()
        _emit(1, 20, f"② 音轨已就绪（时长 {dur_fmt}），正在通过 Whisper ({model.split('/')[-1]}) 识别语音与字级时间戳…")

        data_fields: dict[str, object] = {
            "model": model,
            "response_format": "verbose_json",
            "timestamp_granularities[]": ["word", "segment"],
            "vad_filter": "true",
        }
        if language and language != "auto":
            data_fields["language"] = language

        def _sync_post():
            with httpx.Client(timeout=httpx.Timeout(600.0, connect=15.0), trust_env=False) as client:
                with wav_path.open("rb") as fh:
                    files = {"file": ("audio.wav", fh, "audio/wav")}
                    return client.post(f"{base}{transcription_path}", data=data_fields, files=files)
        resp = await asyncio.to_thread(_sync_post)
        if token:
            token.check()
        if resp.status_code != 200:
            raise ValueError(f"本地 Whisper 识别失败（HTTP {resp.status_code}）：{resp.text[:400]}")
        _emit(2, 82, "③ GPU 识别完成，正在解析字级时间戳与语音分段…")
        payload = resp.json()

    words = []
    raw_words = payload.get("words") or []
    if not raw_words and isinstance(payload.get("segments"), list):
        for seg in payload["segments"]:
            if isinstance(seg, dict) and isinstance(seg.get("words"), list):
                raw_words.extend(seg["words"])
    for w in raw_words:
        if not isinstance(w, dict):
            continue
        txt = str(w.get("word") or w.get("text") or "")
        if not txt.strip():
            continue
        st = max(0, round(float(w.get("start", 0.0)) * 1_000_000))
        ed = max(st + 20_000, round(float(w.get("end", 0.0)) * 1_000_000))
        words.append({"word": txt, "start_us": st, "end_us": ed})

    segments = []
    for seg in payload.get("segments") or []:
        if not isinstance(seg, dict):
            continue
        txt = str(seg.get("text") or "").strip()
        if not txt:
            continue
        st = max(0, round(float(seg.get("start", 0.0)) * 1_000_000))
        ed = max(st + 40_000, round(float(seg.get("end", 0.0)) * 1_000_000))
        segments.append({"text": txt, "start_us": st, "end_us": ed})

    full_text = str(payload.get("text") or "").strip() or "".join(s["text"] for s in segments)
    if not full_text and words:
        full_text = "".join(w["word"] for w in words).strip()
    if not full_text:
        raise ValueError("未识别出有效语音内容，请检查音频是否静音或损坏")

    return {
        "text": full_text,
        "words": words,
        "segments": segments,
        "duration_us": total_dur_us,
        "model": model,
    }


def _words_to_char_timeline(words: list[dict]) -> list[tuple[str, int, int]]:
    """Map every non-whitespace character in ASR words to an exact (char, start_us, end_us)."""
    timeline = []
    for w in words:
        raw = str(w.get("word") or "")
        chars = [ch for ch in raw if not ch.isspace()]
        if not chars:
            continue
        st, ed = int(w["start_us"]), int(w["end_us"])
        span = max(1, ed - st)
        n = len(chars)
        for idx, ch in enumerate(chars):
            c_st = st + round(span * idx / n)
            c_ed = ed if idx == n - 1 else st + round(span * (idx + 1) / n)
            timeline.append((ch, c_st, max(c_st + 10_000, c_ed)))
    return timeline


def align_shot_subtitle_times(cues: list[dict], asr_result: dict, duration_us: int) -> list[dict]:
    """Place existing cue text on the recognized speech timeline."""
    timeline = [
        (character, start, end)
        for char, start, end in _words_to_char_timeline(asr_result.get("words") or [])
        for character in normal_text(char)
    ]
    if not timeline:
        raise ValueError("没有识别到带时间的语音")

    cue_texts = [normal_text(cue["text"]) for cue in cues]
    reference = "".join(cue_texts)
    spoken = "".join(char for char, _, _ in timeline)
    mismatch = "字幕与配音内容差异较大，无法可靠校准"
    matcher = difflib.SequenceMatcher(None, reference, spoken, autojunk=False)
    if matcher.ratio() < 0.75:
        raise ValueError(mismatch)

    matched = {}
    placed = {}
    for tag, ref_start, ref_end, spoken_start, spoken_end in matcher.get_opcodes():
        if tag == "equal" or (tag == "replace" and ref_end - ref_start == spoken_end - spoken_start):
            positions = dict(zip(range(ref_start, ref_end), range(spoken_start, spoken_end)))
            placed.update(positions)
            if tag == "equal":
                matched.update(positions)

    limit = min(duration_us, int(asr_result["duration_us"]))
    offset = 0
    previous_end = 0
    result = []
    for cue, text in zip(cues, cue_texts):
        indices = range(offset, offset + len(text))
        offset += len(text)
        exact_count = sum(index in matched for index in indices)
        if not exact_count or exact_count < len(text) * 0.65:
            raise ValueError(mismatch)
        positions = [placed[index] for index in indices if index in placed]
        start = max(previous_end, timeline[positions[0]][1])
        end = min(limit, timeline[positions[-1]][2])
        if end - start < 34_000:
            raise ValueError("部分字幕的语音时间太短，无法可靠校准")
        result.append({**cue, "start_us": start, "end_us": end})
        previous_end = end
    return result


def build_ruled_cues(
    asr_result: dict,
    *,
    max_chars: int = 9,
    single_line: bool = True,
    strip_punct: bool = True,
    protected_terms: tuple[str, ...] = (),
) -> list[dict]:
    """Convert faster-whisper result into BingVBox-compliant cues with exact word timestamps."""
    segments = asr_result.get("segments") or []
    words = asr_result.get("words") or []
    total_dur = int(asr_result.get("duration_us") or 0)

    if not segments:
        segments = [{"text": asr_result.get("text", ""), "start_us": 0, "end_us": max(1_000_000, total_dur)}]

    # Build normalized char timeline from word timestamps when available
    char_tl = _words_to_char_timeline(words)
    norm_tl = [(ch.lower(), st, ed) for ch, st, ed in char_tl if _clean_chars(ch)]
    tl_cursor = 0

    cues = []
    for seg in segments:
        seg_text = str(seg.get("text") or "").strip()
        if not seg_text:
            continue
        seg_st = int(seg["start_us"])
        seg_ed = max(seg_st + 60_000, int(seg["end_us"]))

        if single_line:
            parts = split_caption_text(seg_text, max(4, min(24, int(max_chars))), protected_terms)
            if not parts:
                parts = [seg_text]
        else:
            txt = re.sub(r"[，。；、,]+$", "", seg_text).strip() if strip_punct else seg_text
            parts = [txt] if txt else []

        if not parts:
            continue

        # Try exact word-level timestamp alignment for each split part
        if norm_tl:
            seg_cues = []
            local_cursor = tl_cursor
            matched_all = True
            for p_txt in parts:
                p_clean = _clean_chars(p_txt)
                if not p_clean:
                    continue
                # Find p_clean starting near local_cursor
                found_start = None
                found_end = None
                search_end = min(len(norm_tl), local_cursor + max(30, len(p_clean) * 4))
                # First char match
                idx = local_cursor
                matched_indices = []
                for target_ch in p_clean:
                    pos = None
                    for j in range(idx, min(search_end, idx + 8)):
                        if norm_tl[j][0] == target_ch:
                            pos = j
                            break
                    if pos is not None:
                        matched_indices.append(pos)
                        idx = pos + 1
                if matched_indices:
                    found_start = norm_tl[matched_indices[0]][1]
                    found_end = norm_tl[matched_indices[-1]][2]
                    local_cursor = matched_indices[-1] + 1
                    seg_cues.append({
                        "id": uid(),
                        "start_us": found_start,
                        "end_us": max(found_start + 80_000, found_end),
                        "text": p_txt,
                        "provenance": "whisper_word",
                    })
                else:
                    matched_all = False
                    break
            if matched_all and seg_cues:
                tl_cursor = local_cursor
                cues.extend(seg_cues)
                continue

        # Fallback: proportional split inside segment timestamps
        total_len = sum(max(1, len(p.replace(" ", ""))) for p in parts)
        used = 0
        for idx, p_txt in enumerate(parts):
            st = seg_st + round((seg_ed - seg_st) * used / total_len)
            used += max(1, len(p_txt.replace(" ", "")))
            ed = seg_ed if idx == len(parts) - 1 else seg_st + round((seg_ed - seg_st) * used / total_len)
            cues.append({
                "id": uid(),
                "start_us": st,
                "end_us": max(st + 80_000, ed),
                "text": p_txt,
                "provenance": "whisper_segment",
            })

    # Normalize monotonic non-overlapping boundaries
    for i in range(len(cues)):
        if i > 0 and cues[i]["start_us"] < cues[i - 1]["end_us"]:
            mid = (cues[i - 1]["end_us"] + cues[i]["start_us"]) // 2
            cues[i - 1]["end_us"] = max(cues[i - 1]["start_us"] + 60_000, mid)
            cues[i]["start_us"] = cues[i - 1]["end_us"]
        if cues[i]["end_us"] <= cues[i]["start_us"]:
            cues[i]["end_us"] = cues[i]["start_us"] + 120_000
    return cues


def _us_to_srt_time(us: int) -> str:
    ms = max(0, round(us / 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms_part = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms_part:03d}"


def format_srt(cues: list[dict]) -> str:
    blocks = []
    for idx, c in enumerate(cues, 1):
        blocks.append(f"{idx}\n{_us_to_srt_time(c['start_us'])} --> {_us_to_srt_time(c['end_us'])}\n{c['text'].strip()}")
    return "\n\n".join(blocks) + ("\n" if blocks else "")


SUBTITLE_CALIBRATION_SYSTEM_PROMPT = """你是资深短视频口播字幕校对专家。你的任务是结合「参考原文案」，对语音识别（ASR）生成的带编号字幕条目进行精准校对纠错。

必须严格遵守以下规则：
1. 【条目一一对应】输入有 N 条字幕（编号 1 到 N），输出必须严格保持 N 条、编号完全一致，严禁合并、拆分、增加或删除任何条目，以保证时间轴绝对不漂移。
2. 【精准纠偏】以「参考原文案」为准，修正 ASR 的同音错字、谐音误识、专有名词、人名、地名、书名、成语及数字写法（如“元克桓”→“袁克桓”、“故宫只拍第四”→“故宫只排第四”）。
3. 【尊重真实口播】如果口播者临时加了口语衔接词（如“你看”“其实啊”）或跳过了原文某段，不要强行塞入未说出的原文，也不要把实际说出的词强行删空，只做纠错和忠实校对。
4. 【字幕排版规范】保持单行短句风格，去除行尾多余的逗号、句号、顿号（可保留问号、感叹号）。
5. 【严格 JSON 输出】只输出一个合法 JSON 数组，格式为 [{"id":1,"text":"校对后的文字"}, ...]，不要输出任何解释、前言、后缀或 Markdown 代码块标记。"""


def calibrate_cues_local(
    cues: list[dict],
    reference_text: str,
    *,
    strip_punct: bool = True,
    step_cb=None,
) -> tuple[list[dict], int]:
    """Fast local sequence-alignment calibration against reference copy (zero API cost)."""
    ref_raw = str(reference_text or "").strip()
    if not cues or not ref_raw:
        return copy.deepcopy(cues), 0

    if step_cb:
        step_cb(3, 86, "④ 正在执行本地文案校准（字序对齐与同音纠偏）…")

    # Build normalized reference string + index map back to raw reference_text
    ref_norm_chars = []
    ref_raw_pos = []
    for pos, ch in enumerate(ref_raw):
        if _clean_chars(ch):
            ref_norm_chars.append(ch.lower())
            ref_raw_pos.append(pos)
    ref_norm = "".join(ref_norm_chars)
    if not ref_norm:
        return copy.deepcopy(cues), 0

    # Build normalized ASR string across all cues + each cue's [start, end) span in asr_norm
    asr_norm_parts = []
    cue_spans = []
    cursor = 0
    for c in cues:
        cn = _clean_chars(c.get("text", ""))
        cue_spans.append((cursor, cursor + len(cn)))
        asr_norm_parts.append(cn)
        cursor += len(cn)
    asr_norm = "".join(asr_norm_parts)
    if not asr_norm:
        return copy.deepcopy(cues), 0

    matcher = difflib.SequenceMatcher(None, asr_norm, ref_norm, autojunk=False)
    anchors = [(0, 0)]
    for a, b, size in matcher.get_matching_blocks():
        if size > 0:
            anchors.append((a, b))
            anchors.append((a + size, b + size))
    anchors.append((len(asr_norm), len(ref_norm)))

    def map_pos(a_idx: int) -> int:
        for k in range(len(anchors) - 1):
            a0, b0 = anchors[k]
            a1, b1 = anchors[k + 1]
            if a0 <= a_idx <= a1:
                if a1 == a0:
                    return b0
                return round(b0 + (b1 - b0) * (a_idx - a0) / (a1 - a0))
        return len(ref_norm)

    result = copy.deepcopy(cues)
    changed = 0
    for idx, (c_st, c_ed) in enumerate(cue_spans):
        asr_len = c_ed - c_st
        if asr_len <= 0:
            continue
        r_st = max(0, min(len(ref_norm), map_pos(c_st)))
        r_ed = max(r_st, min(len(ref_norm), map_pos(c_ed)))
        ref_len = r_ed - r_st
        if ref_len <= 0:
            continue
        # Only calibrate when aligned span length is reasonable (avoid overwriting ad-lib speech)
        ratio = ref_len / asr_len
        if not (0.6 <= ratio <= 1.55):
            continue
        # Check similarity so totally unrelated ad-lib lines are preserved
        sim = difflib.SequenceMatcher(None, asr_norm[c_st:c_ed], ref_norm[r_st:r_ed]).ratio()
        if sim < 0.28 and asr_len >= 5:
            continue
        raw_lo = ref_raw_pos[r_st]
        raw_hi = ref_raw_pos[r_ed - 1] + 1
        candidate = ref_raw[raw_lo:raw_hi].strip()
        # Clean stray leading/trailing punctuation
        candidate = re.sub(r"^[，。！？；、,:;.\s]+", "", candidate)
        if strip_punct:
            candidate = re.sub(r"[，。；、,]+$", "", candidate).strip()
        candidate = re.sub(r"\s+", " ", candidate).strip()
        if candidate and candidate != result[idx]["text"]:
            result[idx]["text"] = candidate
            result[idx]["provenance"] = "calibrated_local"
            changed += 1

    if step_cb:
        step_cb(3, 95, f"④ 本地校准完成：共修正 {changed}/{len(result)} 条字幕")
    return result, changed


async def calibrate_cues_llm(
    store,
    llm_profile: dict,
    cues: list[dict],
    reference_text: str,
    *,
    strip_punct: bool = True,
    token=None,
    progress=None,
    step_cb=None,
) -> tuple[list[dict], int]:
    """Calibrate ASR cues against reference copy using user-selected LLM profile."""
    from .providers import API

    ref_raw = str(reference_text or "").strip()
    if not cues:
        return [], 0
    if not llm_profile:
        raise ValueError("请先选择一个可用的 AI 大模型用于字幕校准")

    def _emit(pct: int, msg: str):
        if progress:
            progress(msg)
        if step_cb:
            step_cb(3, pct, msg)

    result = copy.deepcopy(cues)
    batch_size = 50
    total_batches = (len(result) + batch_size - 1) // batch_size
    model_name = llm_profile.get("model") or llm_profile.get("name") or "LLM"
    changed = 0

    for b_idx in range(total_batches):
        if token:
            token.check()
        lo = b_idx * batch_size
        hi = min(len(result), lo + batch_size)
        pct = 84 + round(12 * b_idx / max(1, total_batches))
        _emit(pct, f"④ 正在使用 {model_name} 校准第 {b_idx+1}/{total_batches} 批字幕（第 {lo+1}～{hi} 条）…")

        items = [{"id": i - lo + 1, "text": result[i]["text"]} for i in range(lo, hi)]
        user_payload = (
            f"【参考原文案】\n{ref_raw or '（未提供原文案，请仅修正明显同音错字和标点）'}\n\n"
            f"【待校对字幕 JSON（共 {len(items)} 条，必须严格返回 {len(items)} 条）】\n"
            f"{json.dumps(items, ensure_ascii=False)}"
        )
        api = API(store, llm_profile, token, progress)
        raw = await api.llm(
            SUBTITLE_CALIBRATION_SYSTEM_PROMPT,
            user_payload,
            f"subtitle-calibrate/{digest(user_payload)[:12]}",
        )
        txt = str(raw or "").strip()
        start = txt.find("[")
        end = txt.rfind("]")
        if start < 0 or end <= start:
            raise ValueError(f"AI 校准第 {b_idx+1} 批返回格式异常，未找到 JSON 数组")
        parsed = json.loads(txt[start:end + 1])
        if not isinstance(parsed, list):
            raise ValueError(f"AI 校准第 {b_idx+1} 批返回不是列表")
        by_id = {int(item["id"]): str(item.get("text", "")).strip() for item in parsed if isinstance(item, dict) and "id" in item}
        for offset in range(hi - lo):
            cid = offset + 1
            new_txt = by_id.get(cid, "").strip()
            if strip_punct:
                new_txt = re.sub(r"[，。；、,]+$", "", new_txt).strip()
            if new_txt and new_txt != result[lo + offset]["text"]:
                result[lo + offset]["text"] = new_txt
                result[lo + offset]["provenance"] = "calibrated_llm"
                changed += 1

    _emit(98, f"④ AI 大模型校准完成：共修正 {changed}/{len(result)} 条字幕")
    return result, changed


def plan_shot_alignment(asr_result: dict, cues: list[dict], shots: list[Shot]) -> list[dict]:
    """Align full-length ASR timeline to existing project shots monotonically."""
    total_dur = max(
        int(asr_result.get("duration_us") or 0),
        max((c["end_us"] for c in cues), default=0),
    )
    if not shots:
        return []

    words = asr_result.get("words") or []
    char_tl = _words_to_char_timeline(words)
    norm_tl = [(ch.lower(), st, ed) for ch, st, ed in char_tl if _clean_chars(ch)]

    # Build fallback char timeline from cues if words are absent
    if not norm_tl:
        for c in cues:
            clean = _clean_chars(c["text"])
            if not clean:
                continue
            st, ed = c["start_us"], c["end_us"]
            span = max(1, ed - st)
            for idx, ch in enumerate(clean):
                c_st = st + round(span * idx / len(clean))
                c_ed = ed if idx == len(clean) - 1 else st + round(span * (idx + 1) / len(clean))
                norm_tl.append((ch, c_st, max(c_st + 10_000, c_ed)))

    asr_str = "".join(item[0] for item in norm_tl)
    shot_cleans = [_clean_chars(s.text) for s in shots]
    full_shot_str = "".join(shot_cleans)

    # Map each shot boundary character index in full_shot_str -> index in asr_str
    n_shots = len(shots)
    boundaries_us = [0]
    if asr_str and full_shot_str:
        matcher = difflib.SequenceMatcher(None, full_shot_str, asr_str, autojunk=False)
        blocks = matcher.get_matching_blocks()
        # Build piecewise linear map shot_char_idx -> asr_char_idx
        anchors = [(0, 0)]
        for a, b, size in blocks:
            if size > 0:
                anchors.append((a, b))
                anchors.append((a + size, b + size))
        anchors.append((len(full_shot_str), len(asr_str)))

        def map_idx(target_a: int) -> int:
            for k in range(len(anchors) - 1):
                a0, b0 = anchors[k]
                a1, b1 = anchors[k + 1]
                if a0 <= target_a <= a1:
                    if a1 == a0:
                        return b0
                    return round(b0 + (b1 - b0) * (target_a - a0) / (a1 - a0))
            return len(asr_str)

        cum = 0
        for i in range(n_shots - 1):
            cum += len(shot_cleans[i])
            b_idx = max(0, min(len(norm_tl), map_idx(cum)))
            if 0 < b_idx < len(norm_tl):
                # Split cleanly in the middle of the gap between prev char end and next char start
                prev_end = norm_tl[b_idx - 1][2]
                next_start = norm_tl[b_idx][1]
                t_us = (prev_end + next_start) // 2 if next_start >= prev_end else next_start
            elif b_idx == 0:
                t_us = round(total_dur * (i + 1) / n_shots)
            else:
                t_us = total_dur
            # Keep strictly monotonic with at least 200ms per shot
            min_t = boundaries_us[-1] + 200_000
            max_t = max(min_t, total_dur - 200_000 * (n_shots - 1 - i))
            boundaries_us.append(max(min_t, min(max_t, t_us)))
    else:
        for i in range(1, n_shots):
            boundaries_us.append(round(total_dur * i / n_shots))
    boundaries_us.append(total_dur)

    plan = []
    for i, s in enumerate(shots):
        st, ed = boundaries_us[i], boundaries_us[i + 1]
        if ed <= st:
            ed = st + 200_000
        shot_cues = []
        for c in cues:
            mid = (c["start_us"] + c["end_us"]) // 2
            if (st <= mid < ed) or (i == n_shots - 1 and mid >= st):
                rel_st = max(0, c["start_us"] - st)
                rel_ed = min(ed - st, max(rel_st + 60_000, c["end_us"] - st))
                if rel_ed > rel_st:
                    shot_cues.append({
                        "id": uid(),
                        "start_us": rel_st,
                        "end_us": rel_ed,
                        "text": c["text"],
                        "provenance": c.get("provenance", "whisper_word"),
                    })
        plan.append({
            "index": i,
            "shot_text": s.text.strip(),
            "start_us": st,
            "end_us": ed,
            "duration_us": ed - st,
            "cues": shot_cues,
            "matched_text": " ".join(c["text"] for c in shot_cues),
        })
    return plan


def build_shots_from_cues(asr_result: dict, cues: list[dict], max_shots: int = 20) -> list[dict]:
    """Group cues into natural shots when project has no shots yet."""
    if not cues:
        return []
    total_dur = max(int(asr_result.get("duration_us") or 0), cues[-1]["end_us"])
    groups = []
    cur = []
    cur_chars = 0
    for idx, c in enumerate(cues):
        gap = (c["start_us"] - cur[-1]["end_us"]) if cur else 0
        if cur and (cur_chars + len(c["text"]) > 36 or (gap > 600_000 and cur_chars >= 12)):
            groups.append(cur)
            cur = []
            cur_chars = 0
        cur.append(c)
        cur_chars += len(c["text"])
    if cur:
        groups.append(cur)

    # Merge smallest adjacent groups if exceeding max_shots
    while len(groups) > max(1, max_shots) and len(groups) > 1:
        best = min(range(len(groups) - 1), key=lambda i: sum(len(x["text"]) for x in groups[i]) + sum(len(x["text"]) for x in groups[i + 1]))
        groups[best] = groups[best] + groups[best + 1]
        groups.pop(best + 1)

    plan = []
    for i, grp in enumerate(groups):
        st = 0 if i == 0 else (groups[i - 1][-1]["end_us"] + grp[0]["start_us"]) // 2
        ed = total_dur if i == len(groups) - 1 else (grp[-1]["end_us"] + groups[i + 1][0]["start_us"]) // 2
        if ed <= st:
            ed = st + 200_000
        rel_cues = []
        for c in grp:
            rel_st = max(0, c["start_us"] - st)
            rel_ed = min(ed - st, max(rel_st + 60_000, c["end_us"] - st))
            if rel_ed > rel_st:
                rel_cues.append({
                    "id": uid(),
                    "start_us": rel_st,
                    "end_us": rel_ed,
                    "text": c["text"],
                    "provenance": c.get("provenance", "whisper_word"),
                })
        txt = "".join(c["text"] for c in grp)
        plan.append({
            "index": i,
            "shot_text": txt,
            "start_us": st,
            "end_us": ed,
            "duration_us": ed - st,
            "cues": rel_cues,
            "matched_text": " ".join(c["text"] for c in rel_cues),
        })
    return plan


def apply_alignment_plan_to_project(project, project_dir: Path, src_media: str | Path, plan: list[dict], full_text: str = "", step_cb=None) -> int:
    """Slice audio per shot and write exact audio + duration_us + subtitles to project."""
    audio_dir = Path(project_dir) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    create_new_shots = not bool(project.shots)
    if create_new_shots:
        new_shots = []
        for item in plan:
            new_shots.append(Shot(text=item["shot_text"]))
        project.shots = new_shots
        if full_text:
            if not project.original_text.strip():
                project.original_text = full_text
            project.working_text = full_text
            project.storyboard_text_hash = digest(project.working_text)
            project.storyboard_mode = "ai"

    total = max(1, len(plan))
    applied = 0
    for step_i, item in enumerate(plan):
        idx = item["index"]
        if not (0 <= idx < len(project.shots)):
            continue
        if step_cb:
            pct = 15 + round(80 * step_i / total)
            step_cb(2, pct, f"③ 正在切分第 {step_i+1}/{total} 镜音轨并写入精准字幕…")
        shot = project.shots[idx]
        out_wav = audio_dir / f"whisper_{shot.id}_{idx+1:02d}.wav"
        wav_path, actual_us = slice_audio_to_wav(src_media, item["start_us"], item["end_us"], out_wav)
        # Clamp subtitle cues strictly inside [0, actual_us] for draft.py validation
        cues = []
        for c in item.get("cues") or []:
            st = max(0, min(actual_us - 40_000, int(c["start_us"])))
            ed = max(st + 40_000, min(actual_us, int(c["end_us"])))
            if cues and st < cues[-1]["end_us"]:
                st = cues[-1]["end_us"]
                ed = max(st + 20_000, min(actual_us, ed))
            if st < ed <= actual_us:
                cues.append({
                    "id": uid(),
                    "start_us": st,
                    "end_us": ed,
                    "text": str(c["text"]).strip(),
                    "provenance": c.get("provenance", "whisper_word"),
                })
        if not cues:
            cues = [{
                "id": uid(),
                "start_us": 0,
                "end_us": actual_us,
                "text": (shot.text or item.get("shot_text") or "…").strip(),
                "provenance": "whisper_fallback",
            }]
        shot.audio = str(wav_path)
        shot.duration_us = actual_us
        shot.subtitles = cues
        shot.audio_hash = digest(f"whisper:{Path(src_media).name}:{item['start_us']}:{item['end_us']}")
        shot.audio_history.append({
            "path": str(wav_path),
            "duration_us": actual_us,
            "subtitles": copy.deepcopy(cues),
            "created": now(),
            "source": "whisper_local",
        })
        shot.status = "录音字幕已匹配"
        applied += 1
    if step_cb:
        step_cb(3, 100, f"④ 全部完成：已切分并匹配 {applied} 镜音频与精准字幕")
    project.touch()
    return applied
