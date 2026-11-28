from __future__ import annotations

import asyncio
import base64
import copy
import hmac
import io
import json
import math
import mimetypes
import re
import secrets
import shutil
import tempfile
import time
from contextlib import asynccontextmanager
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import core_bridge as bridge
import httpx
from project_copy import import_project_copy
from project_validation import ProjectDataError, project_issues
from studio_cover import CoverImageAPI, cover_request_prompt, overlay_project_titles, prepend_cover_frame
from core_bridge import (
    COVER_STYLES,
    get_image_profile,
    get_profile,
    get_profile_by_id,
    get_tts_profile,
    list_llm_choices,
    list_profiles,
    prompts,
    sanitize_profile_for_client,
    store,
    tasks,
)

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.comment_templates import render_comment_guide
from app.copy_preflight import PREFLIGHT_SYSTEM, parse_preflight
from app.copy_rewrite import RewriteLengthError, extract_rewritten_text
from app.core import (
    Project,
    Secrets,
    Shot,
    atomic_json,
    digest,
    now,
    parse_image_prompts,
    uid,
)
from app.draft import build_draft
from app.draft_state import draft_content_hash
from app.dynamics import ANIMATIONS, KEYFRAME_MOTIONS, normalize_dynamics
from app.image_prompt_safety import neutralize_for_content_review
from app import intake as intake_service
from app.intake import (
    bootstrap_local_intake_keys,
    classify_video_category,
    extract_video_via_hhm,
    get_intake_config,
    DOUBAO_ASR_SECRET_REF,
    HENGHENGMAO_SECRET_REF,
    save_intake_config,
    transcribe_via_doubao_asr,
)
from app.media import audio_duration, compose_frame, managed_copy
from app.paragraph_storyboard import (
    ECONOMY_MODE,
    lock_paragraph_budget,
    preserve_paragraph_budget,
    split_economy_paragraphs,
)
from app.prompt_results import IMAGE_OUTPUT_CONTRACT
from app.prompts import CATEGORIES
from app.providers import (
    API,
    RATIOS,
    ContentReviewRejected,
    SpeechContentReviewRejected,
    profile_for_kind,
    profile_supports_kind,
    size_for,
)
from app.speech_safety import neutralize_for_tts_review
from app.stepfun_compat import (
    image_options,
    image_prompts_response_format,
    storyboard_id_response_format,
    structured_llm,
    title_response_format,
)
from app.storyboard_policy import (
    first_sentence_end,
    long_shot_issues,
    normalize_long_shots,
    normalize_short_shots,
    storyboard_policy_for_text,
)
from app.storyboard_results import (
    STORYBOARD_OUTPUT_CONTRACT,
    cached_storyboard,
    parse_storyboard,
    storyboard_request_payload,
)
from app.storyboard_state import require_current_storyboard
from app.subtitle_style import (
    LEGACY_STYLE,
    REFERENCE_STYLE,
    SUBTITLE_FONT_OPTIONS,
    layout_subtitles,
    overlay_subtitle,
)
from app.title_results import (
    TITLE_OUTPUT_CONTRACT,
    TITLE_SYSTEM_PROMPT,
    cached_titles,
    parse_titles,
)
from app.whisper_asr import (
    DEFAULT_WHISPER_MODEL,
    DEFAULT_WHISPER_URL,
    WHISPER_MODEL_PRESETS,
    apply_alignment_plan_to_project,
    build_ruled_cues,
    build_shots_from_cues,
    calibrate_cues_llm,
    calibrate_cues_local,
    check_whisper_server,
    format_srt,
    plan_shot_alignment,
    transcribe_local_whisper,
)
from whisper_chunked import transcribe_local_whisper_chunked
from app.workflow import (
    cached_image_prompts,
    image_resolution_metadata,
    llm_safety_rewrite,
    llm_tts_safety_rewrite,
    material_plan,
    project_style,
    review_hash,
)

@asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(store.repair_project_mirrors)
    await asyncio.to_thread(tasks.recover)
    yield


app = FastAPI(title="BingVBox Workbench API", version="1.0.0", lifespan=lifespan)
DEV_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SESSION_COOKIE = "bingvbox_studio_session"
SESSION_KEY = secrets.token_bytes(32)
SESSION_SECONDS = 8 * 60 * 60
BGM_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
project_mutations = Counter()
project_deletions = set()


def _session_signature(value: str) -> str:
    return hmac.digest(SESSION_KEY, value.encode("ascii"), "sha256").hex()


def _has_local_session(request: Request) -> bool:
    value, _, signature = request.cookies.get(SESSION_COOKIE, "").rpartition(".")
    if not re.fullmatch(r"[0-9]{1,12}\.[a-f0-9]{32}", value) or not re.fullmatch(r"[a-f0-9]{64}", signature):
        return False
    expiry = int(value.split(".", 1)[0])
    return expiry > time.time() and hmac.compare_digest(signature, _session_signature(value))


def _intake_keys():
    return Secrets.get(HENGHENGMAO_SECRET_REF), Secrets.get(DOUBAO_ASR_SECRET_REF)


intake_service.bootstrap_local_intake_keys = _intake_keys


@app.middleware("http")
async def protect_local_api(request: Request, call_next):
    if request.url.hostname not in LOCAL_HOSTS:
        return JSONResponse({"detail": "工作台只接受本机访问"}, status_code=403)
    origin = request.headers.get("origin")
    local_origin = f"{request.url.scheme}://{request.url.netloc}"
    if origin and origin not in [local_origin, *DEV_ORIGINS]:
        return JSONResponse({"detail": "请求来源不受信任"}, status_code=403)
    if request.headers.get("sec-fetch-site") == "cross-site" and origin not in DEV_ORIGINS:
        return JSONResponse({"detail": "禁止跨站访问工作台"}, status_code=403)
    path = request.url.path
    if path.startswith("/api/") and path not in {"/api/health", "/api/session"} and not _has_local_session(request):
        return JSONResponse({"detail": "请先建立本机工作台会话"}, status_code=401)
    match = re.fullmatch(r"/api/projects/([a-f0-9]{32})(/.*)?", path)
    if not match or request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
        return await call_next(request)
    pid, rest = match.groups()
    deleting = request.method == "DELETE" and not rest
    if pid in project_deletions or deleting and (project_mutations[pid] or tasks.project_busy(pid)):
        return JSONResponse({"detail": "项目有正在进行的操作，请稍后重试"}, status_code=409)
    if deleting:
        project_deletions.add(pid)
    else:
        project_mutations[pid] += 1
    try:
        return await call_next(request)
    finally:
        if deleting:
            project_deletions.discard(pid)
        else:
            project_mutations[pid] -= 1
            if not project_mutations[pid]:
                del project_mutations[pid]


@app.post("/api/session")
def api_local_session(request: Request):
    if request.headers.get("x-studio-client") != "workbench" or request.headers.get("sec-fetch-site") not in {None, "same-origin"}:
        raise HTTPException(status_code=403, detail="无法建立本机会话")
    value = f"{int(time.time()) + SESSION_SECONDS}.{secrets.token_hex(16)}"
    response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
    response.set_cookie(SESSION_COOKIE, f"{value}.{_session_signature(value)}", max_age=SESSION_SECONDS,
                        httponly=True, samesite="strict", path="/api", secure=request.url.scheme == "https")
    return response


@app.exception_handler(bridge.ProjectConflict)
@app.exception_handler(bridge.TaskBusy)
async def project_conflict(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(ProjectDataError)
async def invalid_project(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)

app.add_middleware(
    CORSMiddleware,
    allow_origins=DEV_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────


def _load_project_or_404(pid: str) -> Project:
    try:
        return store.load(pid)
    except ProjectDataError:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


def _media_url_for(path: Any) -> str:
    raw = str(path or "").strip()
    if not raw:
        return ""
    return f"/api/media?path={quote(raw, safe='')}"


def _subtitle_match_ratio(narration: str, transcript: str) -> float | None:
    def normalize(text: str) -> str:
        return "".join(char.casefold() for char in text if char.isalnum())

    left, right = normalize(narration), normalize(transcript)
    return SequenceMatcher(None, left, right, autojunk=False).ratio() if left and right else None


def _shot_payload(shot_dict: dict[str, Any], idx: int) -> dict[str, Any]:
    s = dict(shot_dict)
    img = str(s.get("image") or "")
    aud = str(s.get("audio") or "")
    dur_us = s.get("duration_us") if type(s.get("duration_us")) is int else 0
    s["index"] = idx + 1
    s["narration"] = str(s.get("text") or "")
    s["image_prompt"] = str(s.get("prompt") or "")
    s["image_path"] = img
    s["audio_path"] = aud
    s["image_url"] = _media_url_for(img)
    s["audio_url"] = _media_url_for(aud)
    s["duration"] = round(dur_us / 1e6, 2) if dur_us else 0.0
    s["history_images"] = s["image_history"] if isinstance(s.get("image_history"), list) else []
    if aud:
        history = s.get("audio_history")
        entry = next((item for item in reversed(history) if isinstance(item, dict) and item.get("path") == aud), {}) if isinstance(history, list) else {}
        cues = s.get("subtitles")
        cues = [cue for cue in cues if isinstance(cue, dict)] if isinstance(cues, list) else []
        source = entry.get("source")
        s["audio_source"] = source or ("tts" if any(cue.get("provenance") == "tts_auto" for cue in cues) else "")
        if source == "whisper_local":
            recognized = "".join(str(cue.get("text") or "") for cue in cues if cue.get("provenance") != "whisper_fallback")
            ratio = _subtitle_match_ratio(s["narration"], recognized)
            s["audio_match_percent"] = round(ratio * 100) if ratio is not None else None
    return s


def _positive_int(value: Any) -> int:
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        raise ValueError("需要正整数")
    number = int(value)
    if number <= 0:
        raise ValueError("需要正整数")
    return number


def _canvas_dimensions(data: dict[str, Any]) -> tuple[int, int, bool]:
    try:
        return _positive_int(data.get("width", 1080)), _positive_int(data.get("height", 1920)), False
    except (ValueError, TypeError, OverflowError):
        return 1080, 1920, True


def _managed_file(path: str, *folders: str) -> Path | None:
    try:
        target = Path(path).resolve()
        if target.is_file() and any(target.is_relative_to((store.root / folder).resolve()) for folder in folders):
            return target
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _project_payload(p: Project) -> dict[str, Any]:
    snap = p.snapshot()
    cover_file = store.root / "projects" / p.id / "cover" / "cover.png"
    cover_state = _cover_state(p)
    active_cover = next((item for item in cover_state["history"] if item.get("id") == cover_state.get("active")), None)
    snap["cover_image"] = active_cover["path"] if active_cover else str(cover_file) if cover_file.is_file() else ""
    snap["cover_url"] = _media_url_for(snap["cover_image"])
    snap["cover_history"] = cover_state["history"]
    snap["cover_config"] = active_cover.get("config", {}) if active_cover else {}
    snap["cover_first_frame"] = bool(cover_state.get("first_frame"))
    bgm_folder = store.root / "projects" / p.id / "bgm"
    snap["bgm_options"] = [{"path": str(path), "name": path.name.partition("-")[2] or path.name}
                           for path in bgm_folder.glob("*") if path.is_file() and path.suffix.lower() in BGM_EXTENSIONS
                           and path.resolve().is_relative_to(bgm_folder.resolve())]
    copy_review = store.setting("studio_copy_review:" + p.id, {})
    snap["copy_review"] = copy_review if isinstance(copy_review, dict) and copy_review.get("hash") == digest((p.working_text or p.original_text).strip()) else {}
    title_text = _video_title_text(p)
    snap["video_titles_stale"] = bool(title_text and (p.hook_title.strip() or p.person_name.strip())
                                      and p.title_source_hash != digest(title_text))

    w, h, invalid_canvas = _canvas_dimensions(snap)
    snap.update(width=w, height=h)
    if invalid_canvas:
        snap["data_warning"] = "项目画布数据有误，请重新选择比例并保存"
    issues = [*getattr(p, "_structure_warnings", []), *project_issues(p)]
    if issues:
        snap["data_warning"] = "；".join(issues)
        snap["structure_repair_required"] = bool(getattr(p, "_structure_warnings", []))
    snap["llm_profile_id"] = store.setting("project_llm:" + p.id, "")
    for item in reversed(p.exports or []):
        saved_path = item.get("path") if isinstance(item, dict) else ""
        if isinstance(saved_path, str) and saved_path and Path(saved_path).is_absolute():
            snap["latest_export"] = {
                "path": saved_path,
                "exists": _file_exists(Path(saved_path) / "draft_content.json"),
                "stale": bool(issues) or item.get("content_hash") != _studio_draft_hash(p),
            }
            break
    snap["name"] = str(snap.get("title") or "")
    snap["video_url"] = str(snap.get("source_url") or "")
    snap["source_text"] = str(snap.get("original_text") or "")
    snap["draft_text"] = str(snap.get("working_text") or "")
    snap["aspect_ratio"] = str(snap.get("ratio") or "9:16")
    snap["orientation"] = "landscape" if w > h else "portrait"
    snap["intake"] = snap.get("intake_info") if isinstance(snap.get("intake_info"), dict) else {}
    snap["show_person_name"] = bool(snap.get("person_name_enabled", False))
    snap["show_disclaimer"] = bool(snap.get("disclaimer_enabled", False))
    snap["art_style"] = str(snap.get("style_id") or "")
    snap["image_model"] = str(snap.get("image_profile_id") or "")
    snap["audio_model"] = str(snap.get("tts_profile_id") or "")
    speed = snap.get("speed")
    snap["speech_rate"] = speed if type(speed) in (int, float) and math.isfinite(speed) else 1.0
    snap["updated_at"] = str(snap.get("updated") or "")

    raw_shots = snap.get("shots") if isinstance(snap.get("shots"), list) else []
    snap["shots"] = [
        _shot_payload(s, idx) for idx, s in enumerate(raw_shots) if isinstance(s, dict)
    ]
    snap["long_shot_warnings"] = [
        {
            "shot_index": item.shot_index,
            "char_count": item.char_count,
            "duration_seconds": round(item.duration_seconds, 1),
            "duration_source": item.duration_source,
            "over_char_limit": item.over_char_limit,
            "over_duration_limit": item.over_duration_limit,
        }
        for item in long_shot_issues(p.shots, p.speed)
    ]
    snap["stale_materials"] = bridge.stale_materials(p) if not issues else {}
    return snap


def _resolve_shot_index(p: Project, shot_ref: str) -> int:
    ref = str(shot_ref or "").strip()
    for idx, s in enumerate(p.shots):
        if str(getattr(s, "id", "")) == ref:
            return idx
    try:
        idx = int(ref)
        if 0 <= idx < len(p.shots):
            return idx
    except ValueError:
        pass
    raise HTTPException(status_code=404, detail=f"镜头不存在: {shot_ref}")


def _file_exists(path: Any) -> bool:
    if not path:
        return False
    try:
        return Path(str(path)).is_file()
    except OSError:
        return False


def _format_cover_title_lines(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return ""
    if "\n" in raw:
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        return "\n".join(lines[:3])
    if len(raw) <= 9:
        return raw
    mid = len(raw) // 2
    for sep in ("，", "、", "：", " ", "—", "|"):
        candidates = [i for i, ch in enumerate(raw) if ch == sep and 3 <= i <= len(raw) - 3]
        if candidates:
            cut = min(candidates, key=lambda i: abs(i - mid))
            return raw[:cut].strip() + "\n" + raw[cut + 1 :].strip()
    return raw[:mid].strip() + "\n" + raw[mid:].strip()


def _build_cover_prompt(
    project: Project,
    scene_desc: str,
    style_key: str,
    title_raw: str,
    subtitle_raw: str,
    tag_raw: str = "",
) -> str:
    style_info = next((item for item in COVER_STYLES if item[0] == style_key), COVER_STYLES[0])
    proj_style = project_style(project, prompts, store)
    proj_style_name = proj_style.get("name", "默认画风")
    title_fmt = _format_cover_title_lines(title_raw)
    subtitle = str(subtitle_raw or "").strip()
    tag = str(tag_raw or "").strip()

    parts = [f"短视频高点击封面海报设计。画面主体内容（以实际文案为准）：{scene_desc.strip()}。"]
    parts.append(
        f"视觉画风请融合当前项目画风「{proj_style_name}」进行统一渲染，排版布局参考「{style_info[1]}」：{style_info[2]}。"
    )
    text_specs: list[str] = []
    if title_fmt:
        if "\n" in title_fmt:
            lines = title_fmt.splitlines()
            line_desc = " / ".join(f"第{i+1}行「{ln}」" for i, ln in enumerate(lines))
            text_specs.append(f"主标题必须严格分成{len(lines)}行清晰排版：{line_desc}，字号超大醒目、笔画完整准确")
        else:
            text_specs.append(f"主标题「{title_fmt}」，字号超大醒目、笔画完整准确")
        if tag:
            text_specs.append(
                f"在主标题旁边（紧跟主标题末尾或主标题正旁侧）排版小号分集标签「{tag}」，作为主标题组合的有机组成部分，风格与主标题协调"
            )
    elif tag:
        text_specs.append(f"醒目小号标签「{tag}」")
    if subtitle:
        text_specs.append(f"副标题「{subtitle}」，排布在主标题下方，清晰易读且不喧宾夺主")
    if text_specs:
        parts.append("封面文字直接由AI生图一次性精致渲染在画面中（无需后期加字）：" + "；".join(text_specs) + "。")
    parts.append(
        "严格禁止出现任何视频播放按钮、白色圆形播放三角形图标、博主昵称、账号头像、平台Logo、点赞图标、水印或手机边框；所有中文汉字必须工整准确无乱码错字。"
    )
    return "\n".join(parts)


def _normalize_ai_storyboard(shots: list[Shot], text: str) -> list[Shot]:
    if not shots:
        return shots
    end = first_sentence_end(text)
    if shots[0].source_range != [0, end]:
        boundaries = [end]
        boundaries.extend(
            shot.source_range[1]
            for shot in shots
            if len(shot.source_range) == 2 and shot.source_range[1] > end
        )
        boundaries = sorted(set(boundaries))
        if not boundaries or boundaries[-1] != len(text):
            boundaries.append(len(text))
        start = 0
        rebuilt: list[Shot] = []
        for boundary in boundaries:
            if boundary <= start:
                continue
            rebuilt.append(Shot(text=text[start:boundary], source_range=[start, boundary]))
            start = boundary
        shots = rebuilt
    policy = storyboard_policy_for_text(text)
    shots = normalize_long_shots(shots, max_chars=policy.max_shot_chars)
    normalized = normalize_short_shots(shots, max_chars=policy.max_shot_chars)
    if "".join(shot.text for shot in normalized) != text:
        raise ValueError("自适应分镜未能完整覆盖原文，未采用本次结果")
    return normalized


def _clamp_shots_to_range(shots: list[Shot], max_shots: int) -> list[Shot]:
    out = list(shots)
    limit = max(1, int(max_shots))
    while len(out) > limit and len(out) > 1:
        # Keep the opening sentence independent whenever limit >= 2.
        start_idx = 1 if (limit >= 2 and len(out) > 2) else 0
        best = min(
            range(start_idx, len(out) - 1),
            key=lambda i: len(out[i].text or "") + len(out[i + 1].text or ""),
        )
        a, b = out[best], out[best + 1]
        a.text = (a.text or "") + (b.text or "")
        if a.source_range and b.source_range:
            a.source_range = [a.source_range[0], b.source_range[1]]
        out.pop(best + 1)
    return out


_LEGACY_ANIM_TO_MOTION: dict[str, str] = {
    "放大": "zoom_in",
    "缩小": "zoom_out",
    "左移": "pan_left",
    "右移": "pan_right",
    "上移": "kenburns_up",
    "下移": "kenburns_down",
}


def _sanitize_dynamics_template(raw: Any) -> dict[str, Any]:
    if raw is None:
        return normalize_dynamics({"animation": ["缩放"], "motion": [], "strength": 1.0})
    if not isinstance(raw, dict):
        raise ValueError("图片动态模板必须是有效配置")
    raw_anims = raw.get("animation", ["缩放"])
    if raw_anims is None or raw_anims == "" or raw_anims == "none":
        raw_anims = []
    elif isinstance(raw_anims, str):
        raw_anims = [raw_anims]
    if not isinstance(raw_anims, list):
        raise ValueError("动态效果列表无效")

    raw_motions = raw.get("motion", [])
    if raw_motions is None or raw_motions == "" or raw_motions == "none":
        raw_motions = []
    elif isinstance(raw_motions, str):
        raw_motions = [raw_motions]
    if not isinstance(raw_motions, list):
        raise ValueError("运镜效果列表无效")

    anims: list[str] = []
    motions: list[str] = list(raw_motions)
    for name in raw_anims:
        if name in ("", "none", "无", None):
            continue
        if isinstance(name, str) and name in _LEGACY_ANIM_TO_MOTION:
            mapped = _LEGACY_ANIM_TO_MOTION[name]
            if mapped not in motions:
                motions.append(mapped)
        else:
            anims.append(name)
    return normalize_dynamics({
        "animation": anims,
        "motion": motions,
        "strength": raw.get("strength", 1.0),
    })


# ─────────────────────────────────────────────────────────────────────────────
# Health, Meta, Media
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return {"ok": True, "application": "bingvbox-studio"}


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    prompts.sync_overrides()
    categories = [{"key": k, "name": v[0]} for k, v in CATEGORIES.items()]
    custom_styles = store.setting("custom_styles", []) or []
    styles = list(custom_styles) + list(prompts.styles)
    subtitle_fonts = [{"label": label, "value": val} for label, val in SUBTITLE_FONT_OPTIONS]
    cover_styles = [{"key": k, "name": n, "description": d} for k, n, d in COVER_STYLES]
    whisper_models = [{"label": label, "value": val} for label, val in WHISPER_MODEL_PRESETS]
    return {
        "categories": categories,
        "styles": styles,
        "subtitle_fonts": subtitle_fonts,
        "cover_styles": cover_styles,
        "common_ratios": ["9:16", "3:4", "16:9", "4:3"],
        "resolutions": ["1K", "2K"],
        "whisper_models": whisper_models,
        "dynamics_animations": [{"value": k, "label": v} for k, v in ANIMATIONS.items()],
        "dynamics_motions": [{"value": k, "label": v} for k, v in KEYFRAME_MOTIONS.items()],
    }


@app.get("/api/media")
def api_media(path: str = Query(..., description="Absolute local path to media file")) -> FileResponse:
    target = _managed_file(path, "projects", "lab", "uploads")
    if not target:
        raise HTTPException(status_code=404, detail="媒体文件不存在")
    media_type, _ = mimetypes.guess_type(str(target))
    if not media_type or media_type == "image/svg+xml" or not media_type.startswith(("image/", "audio/", "video/")):
        raise HTTPException(status_code=404, detail="媒体文件格式不受支持")
    return FileResponse(path=str(target), media_type=media_type, headers={"X-Content-Type-Options": "nosniff"})


# ─────────────────────────────────────────────────────────────────────────────
# Projects CRUD
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    rows: list[dict[str, Any]] = []
    with store.connect() as c:
        db_rows = c.execute(
            "SELECT id, title, updated, data FROM projects ORDER BY updated DESC"
        ).fetchall()
    for r in db_rows:
        try:
            data = json.loads(r["data"] or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        shots = data.get("shots") if isinstance(data.get("shots"), list) else []
        img_done = sum(1 for s in shots if isinstance(s, dict) and _file_exists(s.get("image")))
        audio_done = sum(1 for s in shots if isinstance(s, dict) and _file_exists(s.get("audio")))
        w, h, invalid_canvas = _canvas_dimensions(data)
        ratio_val = str(data.get("ratio") or ("16:9" if w > h else "9:16"))
        title_val = str(data.get("title") or r["title"] or "未命名作品")
        upd_val = str(r["updated"] or data.get("updated") or "")
        try:
            project = Project.from_dict(data)
            blockers = _draft_blockers(project)
        except (TypeError, ValueError, AttributeError, KeyError):
            blockers = ["项目数据格式异常"]
        rows.append(
            {
                "id": r["id"],
                "title": title_val,
                "name": title_val,
                "book_name": str(data.get("book_name") or ""),
                "category": str(data.get("category") or "general"),
                "width": w,
                "height": h,
                "ratio": ratio_val,
                "aspect_ratio": ratio_val,
                "orientation": "landscape" if w > h else "portrait",
                "shot_count": len(shots),
                "img_done": img_done,
                "audio_done": audio_done,
                "updated": upd_val,
                "updated_at": upd_val,
                "source_url": str(data.get("source_url") or ""),
                "video_url": str(data.get("source_url") or ""),
                "data_warning": "画布数据有误，请打开项目检查" if invalid_canvas else "",
                "export_blockers": blockers,
            }
        )
    return {"projects": rows}


def _draft_blockers(project):
    if issues := project_issues(project):
        return issues
    if not project.shots:
        return ["没有分镜"]
    blockers = []
    try:
        require_current_storyboard(project)
        if project.storyboard_text_hash and project.storyboard_text_hash != digest(project.working_text):
            raise ValueError("文案已修改，请更新分镜")
    except ValueError as exc:
        blockers.append(str(exc))
    if bridge.stale_materials(project):
        blockers.append("素材需要确认")
    for index, shot in enumerate(project.shots, start=1):
        missing = [label for attr, label in (("image", "图片"), ("audio", "配音")) if not _file_exists(getattr(shot, attr))]
        if not shot.subtitles:
            missing.append("字幕")
        if missing:
            blockers.append(f"第 {index} 镜缺少{'、'.join(missing)}")
    if project.bgm_mode == "custom" and (not project.bgm or not _file_exists(project.bgm)):
        blockers.append("背景音乐文件丢失")
    if (project.bgm_mode == "auto_reference" or project.bgm_mode == "custom" and project.bgm) and project.bgm_volume == 0:
        blockers.append("背景音乐增益为 0")
    try:
        _selected_cover(project)
    except ValueError as exc:
        blockers.append(str(exc))
    return blockers


ALLOWED_PROJECT_FIELDS = {
    "title",
    "book_name",
    "source_url",
    "intake_info",
    "comment_guide",
    "comment_template_id",
    "person_name",
    "person_name_enabled",
    "disclaimer_text",
    "disclaimer_enabled",
    "hook_title",
    "hook_title_enabled",
    "category",
    "width",
    "height",
    "fps",
    "style_id",
    "ratio",
    "resolution",
    "image_profile_id",
    "tts_profile_id",
    "voice_id",
    "speed",
    "split_mode",
    "original_text",
    "working_text",
    "shots",
    "dynamics_template",
    "bgm_mode",
    "bgm",
    "bgm_volume",
    "bgm_fade",
    "narration_volume",
    "cover_title",
    "title_template_version",
    "subtitle_size",
    "subtitle_y",
    "subtitle_color",
    "subtitle_preset",
    "subtitle_font",
    "subtitle_bold",
    "subtitle_border_width",
    "subtitle_background",
    "subtitle_background_color",
    "subtitle_background_alpha",
    "subtitle_background_round",
    "subtitle_background_width",
    "subtitle_background_height",
    "subtitle_max_width",
    "subtitle_single_line",
    "subtitle_max_chars",
    "subtitle_layout_version",
}

PROJECT_ALIAS_PAIRS: list[tuple[str, str]] = [
    ("name", "title"),
    ("video_url", "source_url"),
    ("source_text", "original_text"),
    ("draft_text", "working_text"),
    ("aspect_ratio", "ratio"),
    ("intake", "intake_info"),
    ("show_person_name", "person_name_enabled"),
    ("show_disclaimer", "disclaimer_enabled"),
    ("art_style", "style_id"),
    ("track", "category"),
    ("image_model", "image_profile_id"),
    ("audio_model", "tts_profile_id"),
    ("voice", "voice_id"),
    ("speech_speed", "speed"),
    ("speech_rate", "speed"),
]


def _resolve_style_id(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return "realistic"
    all_styles = list(store.setting("custom_styles", []) or []) + list(prompts.styles)
    for st in all_styles:
        if isinstance(st, dict) and str(st.get("id") or "") == s:
            return s
    for st in all_styles:
        if isinstance(st, dict) and str(st.get("name") or "") == s:
            return str(st.get("id") or "realistic")
    return "realistic"


def _resolve_category_key(val: str) -> str:
    s = str(val or "").strip()
    if s in CATEGORIES:
        return s
    for k, meta in CATEGORIES.items():
        if isinstance(meta, (tuple, list)) and meta and str(meta[0]) == s:
            return k
    return "general"

SHOT_ALIAS_PAIRS: list[tuple[str, str]] = [
    ("narration", "text"),
    ("image_prompt", "prompt"),
    ("image_path", "image"),
    ("audio_path", "audio"),
    ("history_images", "image_history"),
]

SHOT_FIELD_NAMES = set(Shot.__dataclass_fields__.keys())


def _resolve_alias_value(payload: dict[str, Any], alias_key: str, canon_key: str, current_val: Any) -> tuple[bool, Any]:
    has_alias = alias_key in payload and payload[alias_key] is not None
    has_canon = canon_key in payload and payload[canon_key] is not None
    if has_alias and has_canon:
        if payload[alias_key] != current_val and payload[canon_key] == current_val:
            return True, payload[alias_key]
        return True, payload[canon_key]
    if has_alias:
        return True, payload[alias_key]
    if has_canon:
        return True, payload[canon_key]
    return False, None


def _normalize_shot_dict(item: dict[str, Any], existing: Shot | None = None) -> dict[str, Any]:
    data = dict(item)
    for alias_key, canon_key in SHOT_ALIAS_PAIRS:
        cur = getattr(existing, canon_key, None) if existing is not None else None
        found, val = _resolve_alias_value(data, alias_key, canon_key, cur)
        if found:
            data[canon_key] = val
    if "duration" in data and "duration_us" not in data and data["duration"] is not None:
        try:
            data["duration_us"] = int(round(float(data["duration"]) * 1e6))
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="分镜时长无效") from exc
    if "duration_us" in data:
        try:
            data["duration_us"] = _positive_int(data["duration_us"])
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="分镜时长无效") from exc
    for key in ("text", "prompt", "reference", "image", "audio"):
        if key in data and not isinstance(data[key], str):
            raise HTTPException(status_code=400, detail=f"分镜的 {key} 必须为文本")
    return {k: v for k, v in data.items() if k in SHOT_FIELD_NAMES}


def _apply_project_updates(p: Project, payload: dict[str, Any]) -> None:
    normalized = dict(payload)

    # Resolve bi-directional field aliases
    for alias_key, canon_key in PROJECT_ALIAS_PAIRS:
        cur = getattr(p, canon_key, None)
        found, val = _resolve_alias_value(payload, alias_key, canon_key, cur)
        if found:
            normalized[canon_key] = val

    for field in ("width", "height", "fps"):
        if field in normalized:
            try:
                normalized[field] = _positive_int(normalized[field])
            except (TypeError, ValueError, OverflowError) as exc:
                raise HTTPException(status_code=400, detail=f"{field} 必须为正整数") from exc
    for field in ("title", "book_name", "source_url", "original_text", "working_text",
                  "image_profile_id", "tts_profile_id", "voice_id", "ratio", "resolution"):
        if field in normalized and not isinstance(normalized[field], str):
            raise HTTPException(status_code=400, detail=f"{field} 必须为文本")
    if "shots" in normalized and (not isinstance(normalized["shots"], list)
                                  or any(not isinstance(item, dict) for item in normalized["shots"])):
        raise HTTPException(status_code=400, detail="分镜必须为对象列表")

    # Handle orientation <-> width/height
    if "orientation" in payload and payload["orientation"] in ("landscape", "portrait"):
        ori = payload["orientation"]
        current_width, current_height, _ = _canvas_dimensions(p.snapshot())
        cur_ori = "landscape" if current_width > current_height else "portrait"
        w_changed = "width" in normalized and normalized["width"] != current_width
        h_changed = "height" in normalized and normalized["height"] != current_height
        if (ori != cur_ori and not (w_changed or h_changed)) or ("width" not in payload and "height" not in payload):
            if ori == "landscape":
                normalized["width"] = 1920
                normalized["height"] = 1080
            else:
                normalized["width"] = 1080
                normalized["height"] = 1920

    # Normalize style_id, category, and profile_id::model formats
    if "style_id" in normalized and normalized["style_id"] is not None:
        normalized["style_id"] = _resolve_style_id(str(normalized["style_id"]))
    if "category" in normalized and normalized["category"] is not None:
        normalized["category"] = _resolve_category_key(str(normalized["category"]))
    if "dynamics_template" in normalized and normalized["dynamics_template"] is not None:
        try:
            normalized["dynamics_template"] = _sanitize_dynamics_template(normalized["dynamics_template"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    had_shots = bool(p.shots)
    if had_shots and not p.storyboard_text_hash and p.working_text != normalized.get("working_text", p.working_text):
        p.storyboard_text_hash = digest(p.working_text)
    existing_by_id = {str(s.id): s for s in p.shots}
    for key, val in normalized.items():
        if key not in ALLOWED_PROJECT_FIELDS:
            continue
        if key == "shots":
            if isinstance(val, list):
                new_shots: list[Shot] = []
                for item in val:
                    if isinstance(item, dict):
                        ex = existing_by_id.get(str(item.get("id") or ""))
                        filtered = _normalize_shot_dict(item, ex)
                        new_shots.append(Shot(**filtered))
                p.shots = new_shots
        else:
            setattr(p, key, val)
    if not had_shots and p.shots and p.working_text and "".join(s.text for s in p.shots).strip() == p.working_text.strip():
        p.storyboard_text_hash = digest(p.working_text)


def _prepare_project_llm(project: Project, payload: dict[str, Any]) -> None:
    if "llm_profile_id" in payload or "llm_model" in payload:
        value = payload.get("llm_profile_id", payload.get("llm_model"))
        project._pending_llm_model = str(value or "").strip()


@app.post("/api/projects")
def api_create_project(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    p = Project()
    if payload:
        _apply_project_updates(p, payload)
    _prepare_project_llm(p, payload)
    store.save(p)
    return {"project": _project_payload(p)}


@app.get("/api/projects/{pid}")
def api_get_project(pid: str) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    return {"project": _project_payload(p)}


@app.post("/api/projects/import-copy")
def api_import_project_copy(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    value = str(payload.get("project_path") or "").strip().strip('"')
    if not value:
        raise HTTPException(status_code=400, detail="请填写旧项目目录")
    try:
        project = import_project_copy(store, Path(value))
    except (OSError, TypeError, KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"project": _project_payload(project)}


@app.put("/api/projects/{pid}")
def api_update_project(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    if payload.get("updated") and payload["updated"] != p.updated:
        raise bridge.ProjectConflict()
    _apply_project_updates(p, payload)
    _prepare_project_llm(p, payload)
    if getattr(p, "_structure_warnings", []):
        if payload.get("confirm_structure_repair") is not True or "shots" not in payload:
            raise ProjectDataError("分镜结构已损坏，请确认保留可读镜头并备份原数据")
        atomic_json(store.project_dir(p) / f"project.recovery-{uid()}.json", p._raw_repair_source)
        p._structure_warnings = []
    p.touch()
    store.save(p)
    return {"project": _project_payload(p)}


@app.delete("/api/projects/{pid}")
def api_delete_project(pid: str) -> dict[str, Any]:
    _load_project_or_404(pid)
    if tasks.project_busy(pid):
        raise bridge.TaskBusy("该项目还有任务在运行，请先等待或停止任务")
    try:
        store.delete_project(pid)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True}


# ─────────────────────────────────────────────────────────────────────────────
# Project AI Workflow Endpoints
# ─────────────────────────────────────────────────────────────────────────────


ENHANCED_COMMENT_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "guide_book_steps",
        "name": "书名购书三步法（换行版·含书名）",
        "content": "《{book_name}》购书方法：\n①点击头像进入主页\n②点【商品橱窗】\n③下拉或用🔍按书名查找",
    },
    {
        "id": "guide_book_dot_split",
        "name": "防屏蔽点分隔书名购书法（含书名）",
        "content": "主页橱窗有《{book_name_dot}》，喜欢的朋友可以带回去细细品读❤\n购📚方法：\n①点我头像进入zhu页\n②点【商.品.橱.窗】\n③下拉或用🔍搜《{book_name}》",
    },
    {
        "id": "guide_book_unified_reply",
        "name": "统一回复同款书推荐（含书名）",
        "content": "统一回复下：视频同款📖《{book_name}》我放主页橱窗了，内容讲得特别透彻。需要的家人自取",
    },
    {
        "id": "guide_book_dash_person",
        "name": "人物故事防屏蔽分隔引导（含书名+人物）",
        "content": "关于{person_name}的故事，原著《{book_name_dash}》里还有更多震撼细节！\n①点我头像进主页\n②进【商-品-橱-窗】\n③下拉或用🔍搜索《{book_name}》带回家",
    },
    {
        "id": "guide_general_rich_life",
        "name": "丰富生活好书橱窗（通用·无书名）",
        "content": "🌹丰富生活，喜欢读书的\n1.↖️点我头像进入主页\n2.进【商-品-橱-窗】\n3.下拉或用🔍 搜想要的好物",
    },
    {
        "id": "guide_general_landscape",
        "name": "千山万水历史地理书单（通用·无书名）",
        "content": "走过千山万水，最终都要回到书卷里。大家常问的那些历史地理经典，我都整理在主页【橱窗】里了。静下心翻一翻，把万里山河与千年风骨带回家慢慢品。[爱心][玫瑰]",
    },
    {
        "id": "guide_general_next_ep",
        "name": "老友催更置顶引导（通用·无书名）",
        "content": "感谢老友们的支持。下一集已经更新在置顶视频里❤️❤️。\n更多榜单作品，点一下我的头像进主页就能看到❤️❤️",
    },
    {
        "id": "guide_general_human_heart",
        "name": "规矩与人心情感共鸣（通用·无书名）",
        "content": "前半句是规矩，后半句才是人心。把老话读全了才懂，真正的通达不是冰冷的约束，而是懂你的难处、体谅你的苦。\n想了解更多精彩解读点我头像进【商品橱窗】把视频同款书籍📚带回家",
    },
]

DEFAULT_JIANYING_PRESETS: list[dict[str, Any]] = [
    {
        "id": "preset_reference",
        "name": "原版推荐（黄字黑底单行 · 缩放运镜）",
        "description": "完整沿用原版软件默认推荐参数：剪映默认字体、黄字黑底半透明单行9字、镜头缩放、自动参考配乐",
        "subtitle_preset": "reference",
        "subtitle_font": str(REFERENCE_STYLE.get("subtitle_font", "default")),
        "subtitle_size": float(REFERENCE_STYLE.get("subtitle_size", 12.0)),
        "subtitle_y": float(REFERENCE_STYLE.get("subtitle_y", -0.21510416666666668)),
        "subtitle_color": str(REFERENCE_STYLE.get("subtitle_color", "#FFDE00")),
        "subtitle_bold": bool(REFERENCE_STYLE.get("subtitle_bold", False)),
        "subtitle_border_width": float(REFERENCE_STYLE.get("subtitle_border_width", 0.0)),
        "subtitle_background": bool(REFERENCE_STYLE.get("subtitle_background", True)),
        "subtitle_background_color": str(REFERENCE_STYLE.get("subtitle_background_color", "#000000")),
        "subtitle_background_alpha": float(REFERENCE_STYLE.get("subtitle_background_alpha", 0.5)),
        "subtitle_single_line": bool(REFERENCE_STYLE.get("subtitle_single_line", True)),
        "subtitle_max_chars": int(REFERENCE_STYLE.get("subtitle_max_chars", 9)),
        "dynamics_template": {"animation": ["缩放"], "motion": [], "strength": 1.0},
        "bgm_mode": "auto_reference",
        "bgm_volume": 3.0,
        "bgm_fade": 2.0,
        "disclaimer_enabled": True,
        "disclaimer_text": "图片由AI生成与网络下载\n科普视频，无不良引导",
        "person_name_enabled": True,
        "hook_title_enabled": True,
    },
    {
        "id": "preset_legacy",
        "name": "原版经典（白字黑描边 · 底部多行）",
        "description": "完整沿用原版软件经典样式：剪映默认字体、白字18px黑描边、无底框、底部居下显示",
        "subtitle_preset": "legacy",
        "subtitle_font": str(LEGACY_STYLE.get("subtitle_font", "default")),
        "subtitle_size": float(LEGACY_STYLE.get("subtitle_size", 7.0)),
        "subtitle_y": float(LEGACY_STYLE.get("subtitle_y", -0.78)),
        "subtitle_color": str(LEGACY_STYLE.get("subtitle_color", "#FFFFFF")),
        "subtitle_bold": bool(LEGACY_STYLE.get("subtitle_bold", False)),
        "subtitle_border_width": float(LEGACY_STYLE.get("subtitle_border_width", 18.0)),
        "subtitle_background": bool(LEGACY_STYLE.get("subtitle_background", False)),
        "subtitle_background_color": str(LEGACY_STYLE.get("subtitle_background_color", "#000000")),
        "subtitle_background_alpha": float(LEGACY_STYLE.get("subtitle_background_alpha", 0.5)),
        "subtitle_single_line": bool(LEGACY_STYLE.get("subtitle_single_line", False)),
        "subtitle_max_chars": int(LEGACY_STYLE.get("subtitle_max_chars", 9)),
        "dynamics_template": {"animation": ["缩放"], "motion": [], "strength": 1.0},
        "bgm_mode": "auto_reference",
        "bgm_volume": 3.0,
        "bgm_fade": 2.0,
        "disclaimer_enabled": True,
        "disclaimer_text": "图片由AI生成与网络下载\n科普视频，无不良引导",
        "person_name_enabled": True,
        "hook_title_enabled": True,
    },
    {
        "id": "preset_shufa",
        "name": "庞门正道粗书体（历史书单推荐）",
        "description": "使用原版内置「庞门正道粗书体」，大号黄字黑底单行，适合人物传记与历史文化解说",
        "subtitle_preset": "reference",
        "subtitle_font": "庞门正道粗书体",
        "subtitle_size": 13.0,
        "subtitle_y": -0.22,
        "subtitle_color": "#FFDE00",
        "subtitle_bold": False,
        "subtitle_border_width": 0.0,
        "subtitle_background": True,
        "subtitle_background_color": "#000000",
        "subtitle_background_alpha": 0.5,
        "subtitle_single_line": True,
        "subtitle_max_chars": 9,
        "dynamics_template": {"animation": ["缩放"], "motion": [], "strength": 1.0},
        "bgm_mode": "auto_reference",
        "bgm_volume": 3.0,
        "bgm_fade": 2.0,
        "disclaimer_enabled": True,
        "disclaimer_text": "图片由AI生成与网络下载\n科普视频，无不良引导",
        "person_name_enabled": True,
        "hook_title_enabled": True,
    },
]


def _load_all_comment_templates() -> list[dict[str, str]]:
    saved = store.setting("comment_guide_templates", None)
    if isinstance(saved, list):
        return saved
    legacy = store.setting("comment_templates", None)
    if isinstance(legacy, list):
        return legacy
    return copy.deepcopy(ENHANCED_COMMENT_TEMPLATES)


def _render_comment_guide_enhanced(
    content: str, *, book_name: str = "", title: str = "", person_name: str = ""
) -> str:
    b = (book_name or "").strip()
    b_dot = "·".join(list(b)) if b else ""
    b_dash = "-".join(list(b)) if b else ""
    txt = str(content or "")
    txt = txt.replace("{book_name_dot}", b_dot).replace("{book_name_dash}", b_dash)
    return render_comment_guide(txt, book_name=b, title=title, person_name=person_name)


def _load_jianying_presets() -> list[dict[str, Any]]:
    saved = store.setting("jianying_presets", None)
    items = saved if isinstance(saved, list) else copy.deepcopy(DEFAULT_JIANYING_PRESETS)
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        cloned = copy.deepcopy(item)
        if "dynamics_template" in cloned and cloned["dynamics_template"] is not None:
            try:
                cloned["dynamics_template"] = _sanitize_dynamics_template(cloned["dynamics_template"])
            except ValueError:
                cloned["dynamics_template"] = normalize_dynamics({"animation": ["缩放"], "motion": [], "strength": 1.0})
        out.append(cloned)
    return out


def _get_project_llm_profile(proj: Project | None = None, override_spec: str = "") -> dict[str, Any]:
    saved = store.setting("project_llm:" + proj.id, "") if proj else ""
    return bridge.resolve_model("llm", str(override_spec or saved or "").strip())


COVER_STYLE_NAME_TO_KEY: dict[str, str] = {label: key for key, label, _ in COVER_STYLES}
COVER_STYLE_KEY_TO_NAME: dict[str, str] = {key: label for key, label, _ in COVER_STYLES}


def _resolve_cover_style_key(raw: str) -> str:
    s = str(raw or "").strip()
    if s in COVER_STYLE_KEY_TO_NAME:
        return s
    if s in COVER_STYLE_NAME_TO_KEY:
        return COVER_STYLE_NAME_TO_KEY[s]
    return "paper_ink"


def _cover_state(project):
    saved = store.setting("studio_cover:" + project.id, {})
    state = {"history": [], "active": "", "first_frame": False}
    if isinstance(saved, dict):
        state.update(saved)
    legacy = store.root / "projects" / project.id / "cover" / "cover.png"
    if not state["history"] and legacy.is_file():
        state.update(active="legacy", history=[{"id": "legacy", "path": str(legacy), "config": {"main_title": project.cover_title}}])
    return state


def _selected_cover(project):
    state = _cover_state(project)
    if not state.get("first_frame"):
        return None
    active = next((row for row in state["history"] if row.get("id") == state.get("active")), {})
    path = _managed_file(active.get("path", ""), "projects")
    if path and path.is_relative_to(store.project_dir(project).resolve() / "cover"):
        return path
    raise ValueError("选作首帧的封面已丢失，请重新选择或关闭首帧")


def _studio_draft_hash(project):
    baseline = draft_content_hash(project)
    try:
        cover = _selected_cover(project)
        info = cover.stat() if cover else None
    except (OSError, ValueError):
        return "missing-cover"
    return digest([baseline, str(cover), info.st_size, info.st_mtime_ns]) if info else baseline


def _enrich_alignment_plan(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, row in enumerate(plan or []):
        if not isinstance(row, dict):
            continue
        st_us = int(row.get("start_us") or 0)
        ed_us = int(row.get("end_us") or 0)
        dur_us = int(row.get("duration_us") or max(0, ed_us - st_us))
        matched = str(row.get("matched_text") or row.get("subtitle_text") or row.get("text") or "").strip()
        if not matched and isinstance(row.get("cues"), list):
            matched = " ".join(str(c.get("text") or "").strip() for c in row["cues"] if isinstance(c, dict)).strip()
        shot_txt = str(row.get("shot_text") or row.get("narration") or "").strip()
        confidence = _subtitle_match_ratio(shot_txt, matched)
        idx = int(row.get("index") if row.get("index") is not None else i)
        out.append(
            {
                **row,
                "index": idx,
                "shot_index": idx + 1,
                "start_us": st_us,
                "end_us": ed_us,
                "duration_us": dur_us,
                "start": round(st_us / 1e6, 2),
                "end": round(ed_us / 1e6, 2),
                "duration": round(dur_us / 1e6, 2),
                "shot_text": shot_txt,
                "narration": shot_txt,
                "matched_text": matched,
                "subtitle_text": matched or shot_txt,
                "text": matched or shot_txt,
                "match_percent": round(confidence * 100) if confidence is not None else None,
                "needs_confirmation": confidence is None or confidence < 0.7,
            }
        )
    return out


async def _recognize_cover_titles_from_image(
    cover_path: Path, token: Any, vision_model: str
) -> tuple[str, str, str]:
    if not vision_model:
        return "", "", "not_configured"
    try:
        if not cover_path.is_file():
            return "", "", "failed"
        raw_bytes = cover_path.read_bytes()
        if not raw_bytes or len(raw_bytes) > 8 * 1024 * 1024:
            return "", "", "failed"
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        ext = cover_path.suffix.lower().lstrip(".") or "jpeg"
        mime = "image/png" if ext == "png" else "image/webp" if ext == "webp" else "image/jpeg"
        cfg = bridge.resolve_model("vision", vision_model)
        if cfg.get("provider") != "openai":
            return "", "", "unsupported"
        body = {
            "model": cfg["model"],
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是短视频封面文字识别助手。请准确识别图片封面上的大字主标题和副标题（忽略平台水印、点赞数、时间等UI元素）。"
                        '严格返回 JSON：{"cover_main_title":"主标题","cover_sub_title":"副标题"}，若无则留空字符串。'
                    ),
                },
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "请识别这张短视频封面图片上的主标题和副标题："},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                    ],
                },
            ],
        }
        api = API(store, cfg, token)
        data = await api.request("POST", "chat/completions", json=body)
        txt = str((((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or "").strip()
        st, ed = txt.find("{"), txt.rfind("}")
        if st >= 0 and ed > st:
            parsed = json.loads(txt[st : ed + 1])
            main, sub = (parsed.get(key) for key in ("cover_main_title", "cover_sub_title"))
            if isinstance(main, str) and isinstance(sub, str):
                return main.strip(), sub.strip(), "recognized" if main.strip() or sub.strip() else "empty"
    except bridge.Cancelled:
        raise
    except Exception:
        pass
    return "", "", "failed"


INTAKE_CALIBRATION_SYSTEM_PROMPT = (
    "你是一名专业的中文口播字幕与文案校对编辑。你将收到一段由语音识别(ASR)自动转写的中文口播原始文本，"
    "以及该视频的参考标题/简介/标签。\n"
    "请你严格遵守以下规则校准口播文案：\n"
    "1. 只修正同音错别字、人名/书名/地名/专有名词错误、断句与标点符号。\n"
    "2. 严禁删减、改写、扩写、总结或改变原句意思，必须 100% 保留原有口播内容和结构。\n"
    "3. 按语义转折和口播节奏合理分段（每段 2~4 句，段落之间用空行分隔），方便阅读与后续拆镜。\n"
    "4. 直接输出校准并分段后的完整口播文案正文，不要输出任何解释、前后缀或 Markdown 标题。"
)

PARAGRAPH_FORMAT_SYSTEM_PROMPT = (
    "你是一名中文口播文案排版编辑。你将收到一段尚未合理分段的口播原始文案。\n"
    "请严格遵守以下规则为其分段落：\n"
    "1. 按语义转折、叙事层次和口播呼吸节奏分成清晰自然段，每段约 2~4 句，段落之间空一行（使用两个换行符）。\n"
    "2. 如果原文缺少基本标点，仅补充必要的句号、逗号、问号、感叹号；严禁增删、改写、润色或总结任何原有文字。\n"
    "3. 直接输出分段后的正文，不要输出任何解释、编号或 Markdown 标记。"
)


def _rule_format_paragraphs(text: str, target_chars: int = 120) -> str:
    """Fast deterministic fallback paragrapher when LLM is unavailable."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    # Normalize CRLF
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    # If already has multiple reasonable paragraphs, keep them tidy
    existing = [p.strip() for p in re.split(r"\n\s*\n+", raw) if p.strip()]
    if len(existing) >= 2 and max(len(p) for p in existing) <= 260:
        return "\n\n".join(existing)
    # Collapse single-line caption breaks into continuous text before re-paragraphing
    compact = re.sub(r"\s*\n+\s*", "", raw)
    # Split by sentence-ending punctuation
    sentences = [s.strip() for s in re.split(r"(?<=[。！？!?])", compact) if s.strip()]
    if len(sentences) <= 1:
        # No sentence punctuation: split by commas or fixed char window
        clauses = [c.strip() for c in re.split(r"(?<=[，,；;])", compact) if c.strip()]
        if len(clauses) <= 1:
            chunks = [compact[i : i + target_chars] for i in range(0, len(compact), target_chars)]
            return "\n\n".join(chunks)
        sentences = clauses
    paragraphs: list[str] = []
    buf = ""
    for sent in sentences:
        if buf and len(buf) + len(sent) > target_chars and len(buf) >= 55:
            paragraphs.append(buf.strip())
            buf = sent
        else:
            buf += sent
    if buf.strip():
        paragraphs.append(buf.strip())
    return "\n\n".join(paragraphs)


async def _format_text_paragraphs_ai(
    proj: Project,
    text: str,
    *,
    token: Any = None,
    llm_model_spec: str = "",
    force: bool = False,
) -> tuple[str, bool]:
    """Format raw copy into clean paragraphs via AI (fallback to deterministic rules). Returns (formatted, used_ai)."""
    raw = str(text or "").strip()
    if not raw:
        return "", False
    if not force:
        existing = [p.strip() for p in re.split(r"\n\s*\n+", raw.replace("\r\n", "\n")) if p.strip()]
        if len(existing) >= 2 and max(len(p) for p in existing) <= 260:
            return "\n\n".join(existing), False
    try:
        cfg = _get_project_llm_profile(proj, llm_model_spec)
        llm_api = API(store, cfg, token, lambda _m: None)
        out = (await llm_api.llm(PARAGRAPH_FORMAT_SYSTEM_PROMPT, raw, proj.id + "/paragraph")).strip()
        clean_in = re.sub(r"\s+", "", raw)
        clean_out = re.sub(r"\s+", "", out)
        if out and clean_in and 0.85 <= len(clean_out) / len(clean_in) <= 1.25:
            out_norm = "\n\n".join(p.strip() for p in re.split(r"\n\s*\n+", out.replace("\r\n", "\n")) if p.strip())
            if "\n\n" in out_norm or len(clean_in) < 100:
                return out_norm, True
    except Exception:
        pass
    return _rule_format_paragraphs(raw), False


@app.post("/api/projects/{pid}/intake")
async def api_project_intake(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    share_url = str(payload.get("share_url") or payload.get("video_url") or p.source_url or "").strip()
    url_match = re.search(r"https?://[^\s，。；）>]+", share_url, re.IGNORECASE)
    if url_match:
        share_url = url_match.group()
    step_mode = str(payload.get("step") or "all").strip().lower()
    if step_mode not in ("all", "fetch", "asr", "calibrate"):
        step_mode = "all"
    force_fetch = bool(payload.get("force_fetch", False))
    if step_mode in ("all", "fetch", "asr") and not url_match:
        raise HTTPException(status_code=400, detail="请先输入有效的视频分享链接")
    asr_engine = str(payload.get("asr_engine") or "local_whisper").strip().lower()
    if asr_engine not in ("local_whisper", "doubao"):
        asr_engine = "local_whisper"
    ai_calibrate = bool(payload.get("ai_calibrate", True))
    llm_model_spec = str(payload.get("llm_model") or "").strip()
    vision_model = str(payload.get("vision_model") or "").strip()

    async def work(token, update):
        proj = p
        proj_dir = store.project_dir(proj)
        src_dir = proj_dir / "source" / digest(share_url)[:24]
        src_dir.mkdir(parents=True, exist_ok=True)
        existing_info = dict(proj.intake_info) if isinstance(proj.intake_info, dict) else {}
        if existing_info.get("share_url") != share_url:
            existing_info = {}
        has_cached_fetch = (
            bool(existing_info)
            and bool(existing_info.get("asr_url") or existing_info.get("video_url"))
        )
        request_headers_path = src_dir / "media_headers.json"

        # ── STAGE 1: Fetch via HengHengMao (skip if cached and not forced) ──
        info = existing_info
        if step_mode in ("all", "fetch"):
            if has_cached_fetch and not force_fetch:
                update("① 已命中本地缓存的哼哼猫视频信息，跳过重复调用接口…", stage=0, percent=25)
            else:
                update("① 正在调用哼哼猫解析视频信息…", stage=0, percent=12)
                fetched = await extract_video_via_hhm(
                    store,
                    share_url,
                    token,
                    lambda msg: update(msg, stage=0, percent=22),
                    project_dir=(src_dir / ("refresh-" + uid()) if force_fetch else src_dir),
                )
                info = {k: v for k, v in fetched.items() if k not in ("raw",)}
                info["share_url"] = share_url
                atomic_json(request_headers_path, info.get("headers") or {})
            token.check()

            # Recognize cover main & sub titles if cover_url exists and not yet recognized
            cover_url = str(info.get("cover_url") or "").strip()
            if cover_url and (force_fetch or not info.get("cover_main_title")):
                update("① 正在下载封面并识别封面主/副标题…", stage=0, percent=28)
                cover_file = src_dir / "source_cover.jpg"
                info["cover_ocr_status"] = "download_failed"
                try:
                    dl_headers = dict(info.get("headers") or {})
                    dl_headers.setdefault(
                        "User-Agent",
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                    )
                    async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(20.0)) as client:
                        cresp = await client.get(cover_url, headers=dl_headers)
                        if cresp.status_code < 400 and cresp.content:
                            cover_file.write_bytes(cresp.content)
                            info["cover_local_path"] = str(cover_file)
                            cm, cs, status = await _recognize_cover_titles_from_image(cover_file, token, vision_model)
                            info["cover_ocr_status"] = status
                            if cm:
                                info["cover_main_title"] = cm
                            if cs:
                                info["cover_sub_title"] = cs
                except bridge.Cancelled:
                    raise
                except Exception:
                    pass

            info_clean = {k: v for k, v in info.items() if k not in ("raw", "headers")}
            auto_cat_key, auto_cat_name = classify_video_category(
                info_clean.get("title", ""), info_clean.get("text", ""), info_clean.get("tags") or []
            )
            info_clean.update(auto_category=auto_cat_key, auto_category_name=auto_cat_name)
            atomic_json(src_dir / "video_info.json", info_clean)
            proj.source_url = share_url
            proj.intake_info = info_clean
            if proj.auto_title and info_clean.get("title"):
                proj.title = str(info_clean["title"])[:40]
            proj.touch()
            store.save(proj)
            if step_mode == "fetch":
                update("视频信息与封面标题抓取完成", stage=4, percent=100)
                return {"project": _project_payload(proj), "intake_info": info_clean}

        # ── STAGE 2: ASR Transcription (local_whisper or doubao) ──
        transcript = str(existing_info.get("pending_transcript") or proj.original_text or "").strip()
        used_engine = asr_engine
        if step_mode in ("all", "asr"):
            media_url_src = str(info.get("asr_url") or info.get("audio_url") or info.get("video_url") or "").strip()
            if not media_url_src:
                raise ValueError("尚无已抓取的视频直链，请先点击「仅抓取视频信息」")
            if asr_engine == "local_whisper":
                media_file = src_dir / "source_media.mp4"
                if media_file.is_file() and media_file.stat().st_size > 10_000 and not force_fetch:
                    update("② 已命中本地缓存音轨，直接进入本地 GPU Whisper 转写…", stage=1, percent=45)
                else:
                    update("② 正在下载视频音轨到本地缓存…", stage=1, percent=35)
                    dl_headers = dict(info.get("headers") or {})
                    if not dl_headers and request_headers_path.is_file():
                        dl_headers = json.loads(request_headers_path.read_text(encoding="utf-8"))
                    dl_headers.setdefault(
                        "User-Agent",
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
                    )
                    partial = src_dir / (uid() + ".partial")
                    async with httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(120.0, connect=20.0)) as client:
                        async with client.stream("GET", media_url_src, headers=dl_headers) as resp:
                            if resp.status_code >= 400:
                                raise RuntimeError(f"下载视频直链失败 (HTTP {resp.status_code})")
                            with partial.open("wb") as fh:
                                async for chunk in resp.aiter_bytes(chunk_size=131072):
                                    token.check()
                                    fh.write(chunk)
                    partial.replace(media_file)
                token.check()
                whisper_url = str(store.setting("whisper_url", DEFAULT_WHISPER_URL) or DEFAULT_WHISPER_URL)
                whisper_model = str(store.setting("whisper_model", DEFAULT_WHISPER_MODEL) or DEFAULT_WHISPER_MODEL)
                update(f"③ 正在调用本地 GPU Whisper ({whisper_model}) 极速转写…", stage=2, percent=55)
                asr_res = await transcribe_local_whisper_chunked(
                    media_file,
                    base_url=whisper_url,
                    model=whisper_model,
                    language="zh",
                    token=token,
                    progress=lambda msg: update(f"③ {msg}", stage=2, percent=70),
                )
                transcript = str(asr_res.get("text") or "").strip()
            else:
                update("② 正在调用豆包 V3 语音识别提取口播文案…", stage=1, percent=45)
                asr_out = await transcribe_via_doubao_asr(
                    store,
                    media_url_src,
                    token,
                    lambda msg: update(msg, stage=2, percent=70),
                    project_dir=proj_dir,
                )
                transcript = str(asr_out.get("text") or "").strip()
            token.check()
            if not transcript:
                raise ValueError("本次转写没有识别到有效文案")

        # ── STAGE 3: AI Calibration ──
        should_calibrate = (step_mode == "calibrate") or (
            step_mode == "all" and asr_engine == "local_whisper" and ai_calibrate
        )
        calibrated_ok = False
        raw_transcript = transcript
        if should_calibrate:
            if not transcript:
                raise ValueError("当前尚无已识别的原始文案，请先执行「仅识别语音文案」")
            update("④ 正在使用 AI 大模型校准错别字、标点并智能分段…", stage=3, percent=84)
            try:
                cal_cfg = _get_project_llm_profile(proj, llm_model_spec)
                cal_api = API(store, cal_cfg, token, lambda msg: update(f"④ {msg}", stage=3, percent=90))
                ctx_lines = [
                    f"视频标题：{info.get('title', '')}",
                    f"封面主标题：{info.get('cover_main_title', '')}",
                    f"封面副标题：{info.get('cover_sub_title', '')}",
                    f"视频简介：{info.get('text', '')}",
                    f"标签：{', '.join(info.get('tags') or [])}",
                    "",
                    "待校准的原始口播识别文本：",
                    transcript,
                ]
                calibrated = (await cal_api.llm(INTAKE_CALIBRATION_SYSTEM_PROMPT, "\n".join(ctx_lines), proj.id)).strip()
                if calibrated and 0.8 <= len(re.sub(r"\s+", "", calibrated)) / max(1, len(re.sub(r"\s+", "", transcript))) <= 1.25:
                    transcript = calibrated
                    calibrated_ok = True
                elif step_mode == "calibrate":
                    raise ValueError("校准返回的文案长度变化过大，已保留原文")
            except Exception as cal_exc:
                if step_mode == "calibrate":
                    raise
                update(f"④ AI 校准跳过（已保留识别原文）：{cal_exc}", stage=3, percent=92)

        # Ensure paragraph formatting regardless of ASR engine / calibration mode
        if transcript:
            update("④ 正在整理原始文案自然段…", stage=3, percent=94)
            transcript, _used_ai_para = await _format_text_paragraphs_ai(
                proj, transcript, token=token, llm_model_spec=llm_model_spec, force=False
            )

        transcript_file = src_dir / "asr_transcript.txt"
        transcript_file.write_text(raw_transcript, encoding="utf-8")

        auto_cat_key, auto_cat_name = classify_video_category(
            info.get("title", ""), transcript or info.get("text", ""), info.get("tags") or []
        )
        info_clean = {k: v for k, v in info.items() if k not in ("raw", "headers")}
        info_clean["auto_category"] = auto_cat_key
        info_clean["auto_category_name"] = auto_cat_name
        info_clean["transcript_chars"] = len(transcript)
        info_clean["asr_engine"] = used_engine
        info_clean["ai_calibrated"] = calibrated_ok
        if calibrated_ok:
            info_clean["transcript_reference"] = raw_transcript
            info_clean["transcript_flags"] = _copy_review_flags(raw_transcript, transcript, proj.book_name, proj.person_name)
        if calibrated_ok or proj.original_text.strip() or proj.working_text.strip() or proj.shots:
            info_clean["pending_transcript"] = transcript
        else:
            proj.original_text = proj.working_text = transcript
            info_clean.pop("pending_transcript", None)
        atomic_json(src_dir / "video_info.json", info_clean)

        if share_url:
            proj.source_url = share_url
        proj.intake_info = info_clean
        proj.touch()
        store.save(proj)
        update("⑤ 视频解析与口播识别完成", stage=4, percent=100)
        return {"project": _project_payload(proj), "intake_info": info_clean}

    rec = tasks.submit("intake", work, project_id=pid, initial_message="正在处理视频链接与口播文案…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/copy/format-paragraphs")
async def api_project_format_paragraphs(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    source = str(payload.get("text") if payload.get("text") is not None else (proj.original_text or "")).strip()
    if not source:
        raise HTTPException(status_code=400, detail="当前没有可分段的文案内容")
    llm_model_spec = str(payload.get("llm_model") or "").strip()
    formatted, used_ai = await _format_text_paragraphs_ai(
        proj, source, llm_model_spec=llm_model_spec, force=True
    )
    if payload.get("save", False):
        proj.original_text = formatted
        if not proj.working_text.strip() or payload.get("sync_working", False):
            proj.working_text = formatted
        proj.touch()
        store.save(proj)
        return {"text": formatted, "used_ai": used_ai, "project": _project_payload(proj)}
    return {"text": formatted, "used_ai": used_ai}


@app.post("/api/projects/{pid}/intake/apply")
def api_apply_intake(pid: str) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    info = dict(project.intake_info)
    transcript = str(info.pop("pending_transcript", "") or "").strip()
    if not transcript or info.get("share_url") != project.source_url:
        raise HTTPException(status_code=409, detail="没有与当前链接匹配的待应用文案")
    project.original_text = transcript
    if not project.working_text.strip() and not project.shots:
        project.working_text = transcript
    project.intake_info = info
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


def _extract_raw_copy_text(raw: str) -> str:
    value = str(raw or "").strip()
    blocks = re.findall(r"```(?:[^\n`]*)\n([\s\S]*?)```", value)
    result = blocks[-1].strip() if blocks else value
    return re.sub(r"^(?:最终文案|改写后文案|正文)\s*[:：]\s*", "", result).strip()


def _copy_numeric_changed(before: str, after: str) -> bool:
    return re.findall(r"\d+(?:\.\d+)?", before or "") != re.findall(r"\d+(?:\.\d+)?", after or "")


def _copy_request(project, role):
    if role in ("review", "preflight"):
        source = (project.working_text or project.original_text).strip()
    else:
        source = (project.original_text or project.working_text).strip()
    if role == "review":
        system = prompts.get(37)
    elif role == "preflight":
        system = PREFLIGHT_SYSTEM
    else:
        system = prompts.role(project.category, "rewrite")
    if role != "preflight" and project.book_name.strip():
        system += f"\n本项目填写的书名为《{project.book_name.strip()}》。遇到原文未给出的书目信息时请保留不确定性。"
    signature = digest([role, project.original_text, project.working_text, project.category,
                        project.book_name, project.person_name, system])
    return source, system, signature


@app.post("/api/projects/{pid}/rewrite")
async def api_project_rewrite(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    role = str(payload.get("role") or "rewrite").strip()
    if role not in ("rewrite", "review"):
        raise HTTPException(status_code=400, detail="role 仅支持 rewrite 或 review")

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text, system, signature = _copy_request(proj, role)
        if not source_text:
            raise ValueError("请先填写原始文案")
        cfg = _get_project_llm_profile(proj)
        update(
            "正在使用 AI 改写二创文案…" if role == "rewrite" else "正在使用 AI 检查润色文案…",
            stage=0,
            percent=20,
        )
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=50))
        length_warning = False
        rounds_tried = 1
        if role == "review":
            raw = await api.llm(system, source_text, proj.id)
            token.check()
            _, separator, result = raw.partition("---整理后的完整文案---")
            if not separator or not result.strip() or getattr(api, "llm_finish_reason", None) in ("length", "max_tokens"):
                update("检查结果缺少完整正文", stage=1, percent=100)
                return {"copy_review_raw": raw}
        else:
            valid_candidates: list[tuple[float, int, str]] = []
            fallback_candidates: list[tuple[float, int, str, float]] = []
            truncated_count = 0
            for round_no in range(1, 4):
                rounds_tried = round_no
                token.check()
                round_system = system if round_no == 1 else (
                    system
                    + f"\n\n这是第 {round_no}/3 轮改写。上轮字数不符合原文 ±20% 要求，"
                      "请在内部自评开头吸引力、口语自然度、信息完整度和字数约束并修正；最终只输出正文。"
                )
                if round_no > 1:
                    update(f"首轮字数超出范围，正在进行第 {round_no}/3 轮改写…", stage=0, percent=20 + round_no * 20)
                raw = await api.llm(round_system, source_text, proj.id if round_no == 1 else f"{proj.id}/rewrite-r{round_no}")
                token.check()
                if getattr(api, "llm_finish_reason", None) in ("length", "max_tokens"):
                    truncated_count += 1
                    continue
                try:
                    candidate, parsed = extract_rewritten_text(raw, source_text)
                    similarity = SequenceMatcher(None, source_text, candidate).ratio()
                    score = round(100 - abs(1 - parsed["length_ratio"]) * 40 + (1 - similarity) * 10, 3)
                    valid_candidates.append((score, -round_no, candidate))
                    break
                except RewriteLengthError as err:
                    extracted = _extract_raw_copy_text(raw)
                    if extracted:
                        fallback_candidates.append((abs(1 - err.ratio), round_no, extracted, err.ratio))
                except ValueError:
                    pass
            if valid_candidates:
                _, _, result = max(valid_candidates)
            elif fallback_candidates:
                _, _, result, best_ratio = min(fallback_candidates, key=lambda item: (item[0], item[1]))
                length_warning = True
            elif truncated_count:
                raise ValueError("模型返回的改写稿被截断，请重新生成")
            else:
                raise ValueError("模型没有返回有效工作稿")
        revised = result.strip()
        if not revised:
            raise ValueError("模型没有返回有效工作稿")
        token.check()
        flags = _copy_review_flags(source_text, revised, proj.book_name, proj.person_name)
        numeric_changed = _copy_numeric_changed(source_text, revised)
        if length_warning:
            ratio_pct = round(len(revised) / max(1, len(source_text.strip())) * 100)
            flags = [
                f"字数超出 ±20% 建议范围（原文 {len(source_text.strip())} 字，候选 {len(revised)} 字，比例 {ratio_pct}%），请人工核对后再决定是否应用"
            ] + flags
        update("候选文案已生成，等待确认", stage=1, percent=100)
        return {"copy_candidate": {"role": role, "before": source_text, "after": revised,
                                    "source_label": "原稿" if (role == "rewrite" and proj.original_text) or not proj.working_text else "当前工作稿",
                                    "input_signature": signature,
                                    "flags": flags,
                                    "numeric_changed": numeric_changed,
                                    "length_warning": length_warning,
                                    "requires_ack": bool(length_warning or numeric_changed),
                                    "rounds_tried": rounds_tried}}

    rec = tasks.submit("rewrite", work, project_id=pid, initial_message="正在处理文案…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/copy/preflight")
async def api_project_copy_preflight(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text, system, signature = _copy_request(proj, "preflight")
        if not source_text:
            raise ValueError("请先填写口播文案")
        cfg = _get_project_llm_profile(proj)
        update("正在进行保守合规预审（保留原文结构与数字）…", stage=0, percent=30)
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        raw = await api.llm(system, source_text, proj.id + "/copy-preflight")
        token.check()
        try:
            revised, report = parse_preflight(raw, source_text)
        except (ValueError, json.JSONDecodeError) as exc:
            revised = source_text
            report = {
                "risk_level": "unknown",
                "summary": "预审返回格式不完整，已安全保留原文。",
                "changes": [],
                "visual_notes": [],
                "guarded_original": True,
                "parse_error": str(exc),
            }
        flags = _copy_review_flags(source_text, revised, proj.book_name, proj.person_name)
        for ch in report.get("changes", []) or []:
            if isinstance(ch, dict) and ch.get("original"):
                flags.append(f"[{ch.get('category') or '风险'}] {ch.get('original')} -> {ch.get('replacement') or '建议调整'}（{ch.get('reason') or ''}）")
        numeric_changed = _copy_numeric_changed(source_text, revised)
        update("合规预审已完成，请核对结果", stage=1, percent=100)
        return {
            "copy_candidate": {
                "role": "preflight",
                "before": source_text,
                "after": revised,
                "source_label": "当前工作稿",
                "input_signature": signature,
                "flags": flags[:30],
                "numeric_changed": numeric_changed,
                "length_warning": False,
                "requires_ack": bool(report.get("guarded_original") or numeric_changed),
                "preflight_report": report,
            }
        }

    rec = tasks.submit("copy_preflight", work, project_id=pid, initial_message="正在进行文案合规预审…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


def _copy_review_flags(before, after, *known_terms):
    pattern = r"《[^》]+》|\d+(?:[.,]\d+)*\s*[%％]?|[〇零一二两三四五六七八九十百千万亿]+(?=[年岁月日元次章页])"
    old, new = (set(re.findall(pattern, text)) for text in (before, after))
    flags = [f"原稿有、候选未找到：{value}" for value in sorted(old - new)]
    flags += [f"候选新增：{value}" for value in sorted(new - old)]
    flags += [f"已知专名出现次数变化：{term}" for term in known_terms if term and before.count(term) != after.count(term)]
    return flags[:30]


@app.post("/api/projects/{pid}/copy/apply")
def api_apply_copy_candidate(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    record = tasks.get(str(payload.get("task_id") or ""))
    candidate = (record.get("result") or {}).get("copy_candidate") if (
        record and record.get("project_id") == pid and record.get("status") == "succeeded"
    ) else None
    if not candidate or candidate.get("role") not in ("review", "rewrite", "preflight"):
        raise HTTPException(status_code=409, detail="找不到可采纳的文案候选，请重新生成")
    try:
        _, _, signature = _copy_request(project, candidate["role"])
    except (KeyError, ValueError):
        signature = None
    if not signature or candidate.get("input_signature") != signature:
        raise HTTPException(status_code=409, detail="文案、赛道、书名、人物名或提示词已变化，请重新生成候选")
    preserve_paragraph_budget(project, candidate["before"], candidate["after"])
    project.working_text = candidate["after"]
    if candidate["role"] == "rewrite":
        project.rewrite_input_hash = digest(candidate["before"])
        project.rewrite_output_hash = digest(candidate["after"])
        project.rewrite_report = {"mode": "manual_adoption", "flags": candidate["flags"]}
    elif candidate["role"] == "preflight":
        project.preflight_input_hash = digest(candidate["before"])
        project.preflight_output_hash = digest(candidate["after"])
        project.preflight_report = candidate.get("preflight_report") or {}
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


@app.post("/api/projects/{pid}/copy/confirm")
def api_confirm_copy(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    text = (project.working_text or project.original_text).strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先填写口播文案")
    similarity = payload.get("similarity")
    if similarity is not None and (type(similarity) not in (float, int) or not 0 <= similarity <= 100):
        raise HTTPException(status_code=400, detail="相似度须为 0 至 100 的百分数")
    project._pending_studio_settings = {"studio_copy_review": {"hash": digest(text), "similarity": similarity, "confirmed": now()}}
    store.save(project)
    return {"project": _project_payload(project)}


@app.post("/api/projects/{pid}/split")
async def api_project_split(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    requested = str(payload.get("text") or initial.working_text or initial.original_text or "").strip()
    confirmed = store.setting("studio_copy_review:" + pid, {})
    if requested and (not isinstance(confirmed, dict) or confirmed.get("hash") != digest(requested)):
        raise HTTPException(status_code=409, detail="请先确认当前口播稿，再开始拆分分镜")
    mode = str(payload.get("mode") or "ai").strip()
    raw_min = payload.get("min_shots")
    raw_max = payload.get("max_shots")
    min_shots = int(raw_min) if raw_min not in (None, "") and int(raw_min) > 0 else 0
    max_shots = int(raw_max) if raw_max not in (None, "") and int(raw_max) > 0 else None
    if max_shots is not None and min_shots > max_shots:
        min_shots = max_shots

    async def work(token, update):
        proj = _load_project_or_404(pid)
        replacing = bool(proj.shots)
        text = str(payload.get("text") or proj.working_text or proj.original_text or "").strip()
        confirmed = store.setting("studio_copy_review:" + pid, {})
        current = (proj.working_text or proj.original_text).strip()
        if current != (initial.working_text or initial.original_text).strip() or not isinstance(confirmed, dict) or confirmed.get("hash") != digest(text):
            raise ValueError("口播稿已修改，请确认后重新提交拆分")
        if not text:
            raise ValueError("请先输入文案后再分镜")
        proj.working_text = text

        def finish(minimum=0):
            token.check()
            warning = f"只生成了 {len(proj.shots)} 镜，少于设定的 {minimum} 镜" if minimum and len(proj.shots) < minimum else ""
            if replacing or warning:
                update("分镜方案已生成，等待确认应用", percent=100)
                return {"split_candidate": proj.snapshot(), "shot_count": len(proj.shots), "warning": warning}
            proj.touch()
            store.save(proj)
            return {"project": _project_payload(proj), "shot_count": len(proj.shots)}

        if mode == "paragraph":
            update("正在按段落拆分分镜…", stage=0, percent=40)
            proj.split_mode = "paragraph"
            lock_paragraph_budget(proj)
            proj.shots = split_economy_paragraphs(proj)
            proj.storyboard_mode = ECONOMY_MODE
            proj.storyboard_text_hash = digest(proj.working_text)
            update(f"按段落分镜完成，共 {len(proj.shots)} 镜", stage=1, percent=100)
            return finish()

        cfg = _get_project_llm_profile(proj)
        policy = storyboard_policy_for_text(text)
        chars_rule = policy.chars_rule
        if max_shots is not None:
            range_min = min_shots or 1
            chars_rule += f" 全片总分镜数请严格控制在 {range_min}～{max_shots} 镜之间（不超过 {max_shots} 镜）。"
        elif min_shots > 0:
            chars_rule += f" 全片总分镜数请不少于 {min_shots} 镜。"
        system = prompts.get(13, CHARS_RULE=chars_rule, RHYTHM_RULE=policy.rhythm_rule)

        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=45))
        sb_cache = cached_storyboard(store, cfg, system, text, proj.id)
        if sb_cache:
            bridge.record_cache_hit("storyboard", cfg)
            shots = _normalize_ai_storyboard(sb_cache[0], text)
            if max_shots is not None:
                shots = _clamp_shots_to_range(shots, max_shots)
            update("已复用上次匹配的 AI 分镜结果", stage=0, percent=65)
        else:
            range_desc = f"{min_shots or policy.min_shots}～{max_shots or policy.max_shots}"
            update(f"正在 AI 拆分分镜（目标 {range_desc} 镜）…", stage=0, percent=25)
            raw = await structured_llm(
                api,
                cfg,
                system + STORYBOARD_OUTPUT_CONTRACT,
                storyboard_request_payload(text),
                proj.id,
                storyboard_id_response_format(cfg),
            )
            shots = _normalize_ai_storyboard(
                parse_storyboard(raw, text, getattr(api, "llm_finish_reason", None), boundary_ids_only=True),
                text,
            )
            if max_shots is not None:
                shots = _clamp_shots_to_range(shots, max_shots)

        proj.shots = shots
        proj.split_mode = "ai"
        proj.storyboard_mode = "ai"
        proj.storyboard_text_hash = digest(proj.working_text)
        update(f"AI 分镜完成，共 {len(shots)} 镜", stage=2, percent=100)
        return finish(min_shots)

    rec = tasks.submit("split", work, project_id=pid, initial_message="正在拆分分镜…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/shots/apply-split")
def api_apply_split(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    task = tasks.get(str(payload.get("task_id") or ""))
    candidate = (task.get("result") or {}).get("split_candidate") if task and task["status"] == "succeeded" else None
    if not candidate or candidate.get("id") != pid:
        raise HTTPException(status_code=404, detail="找不到本项目的待应用分镜")
    if candidate.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    planned = Project.from_dict(candidate)
    for field in ("working_text", "shots", "split_mode", "storyboard_mode", "storyboard_text_hash", "paragraph_budget"):
        setattr(project, field, getattr(planned, field))
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


def _video_title_text(project):
    return project.working_text.strip() or project.original_text.strip()


def _video_title_signature(project):
    return digest([_video_title_text(project), project.hook_title, project.person_name,
                   project.title_template_version, project.title_source_hash])


@app.post("/api/projects/{pid}/video-titles")
async def api_video_titles(pid: str) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    text = _video_title_text(initial)
    if not text:
        raise HTTPException(status_code=400, detail="请先填写口播稿")
    signature = _video_title_signature(initial)

    async def work(token, update):
        project = _load_project_or_404(pid)
        if _video_title_signature(project) != signature:
            raise bridge.ProjectConflict()
        cfg = _get_project_llm_profile(project)
        scope = project.id + "/titles"
        cached = cached_titles(store, cfg, TITLE_SYSTEM_PROMPT, text, scope)
        if cached:
            bridge.record_cache_hit("titles", cfg)
            titles = cached[0]
        else:
            update("正在根据口播稿生成顶部标题与人物名…", percent=30)
            api = API(store, cfg, token, update)
            raw = await structured_llm(api, cfg, TITLE_SYSTEM_PROMPT + TITLE_OUTPUT_CONTRACT,
                                       text, scope, title_response_format(cfg))
            titles = parse_titles(raw, getattr(api, "llm_finish_reason", None))
        token.check()
        return {"title_candidate": {**titles, "input_signature": signature}}

    rec = tasks.submit("video_titles", work, project_id=pid, operation=signature,
                       initial_message="正在生成视频标题候选…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/video-titles/apply")
def api_apply_video_titles(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    text = _video_title_text(project)
    if not text:
        raise HTTPException(status_code=400, detail="请先填写口播稿")
    if payload.get("keep_current") is True:
        if not (project.hook_title.strip() or project.person_name.strip()):
            raise HTTPException(status_code=400, detail="当前没有可沿用的视频标题")
    else:
        task = tasks.get(str(payload.get("task_id") or ""))
        candidate = (task.get("result") or {}).get("title_candidate") if (
            task and task.get("project_id") == pid and task.get("status") == "succeeded"
        ) else None
        if not candidate or candidate.get("input_signature") != _video_title_signature(project):
            raise HTTPException(status_code=409, detail="口播稿或当前标题已变化，请重新生成标题候选")
        project.hook_title = candidate["hook_title"]
        project.person_name = candidate["person_name"]
        if project.title_template_version == 0:
            project.title_template_version = 1
            project.hook_title_enabled = True
            project.person_name_enabled = True
    project.title_source_hash = digest(text)
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


def _require_storyboard(proj: Project) -> None:
    require_current_storyboard(proj)
    if proj.storyboard_text_hash and proj.storyboard_text_hash != digest(proj.working_text):
        raise ValueError("文案已修改，请先重新分镜")


async def _prepare_image_prompts(project, indices, token, update, *, narration=None, reuse=True):
    if not indices:
        return
    cfg = _get_project_llm_profile(project)
    system = prompts.role(project.category, "image")
    api = API(store, cfg, token, lambda msg: update(msg, stage=0))
    storyboard = (project.working_text, project.storyboard_text_hash, project.category,
                  tuple(shot.id for shot in project.shots))
    for offset in range(0, len(indices), 12):
        token.check()
        batch = indices[offset : offset + 12]
        shots = [project.shots[i] for i in batch]
        baseline = [(shot.text, shot.prompt) for shot in shots]
        captions = shots
        if narration is not None:
            captions = [copy.copy(shots[0])]
            captions[0].text = narration
        update(f"正在生成第 {batch[0]+1}～{batch[-1]+1} 镜画面提示词…",
               stage=0, percent=5 + round(14 * offset / len(indices)))
        request = json.dumps([{"id": i, "cap": shot.text} for i, shot in enumerate(captions, 1)], ensure_ascii=False)
        cached = cached_image_prompts(store, cfg, system, request, project.id, captions) if reuse else None
        if cached:
            bridge.record_cache_hit("image_prompt", cfg)
            values = cached[0]
        else:
            raw = await structured_llm(api, cfg, system + IMAGE_OUTPUT_CONTRACT, request,
                                       project.id, image_prompts_response_format(cfg, len(shots)))
            values = parse_image_prompts(raw, captions)
        token.check()

        def apply(latest):
            if (latest.working_text, latest.storyboard_text_hash, latest.category,
                tuple(shot.id for shot in latest.shots)) != storyboard:
                raise bridge.ProjectConflict()
            for index, expected, caption, value in zip(batch, baseline, captions, values):
                shot = latest.shots[index]
                if (shot.text, shot.prompt) != expected:
                    raise bridge.ProjectConflict()
                shot.text, shot.prompt = caption.text, value
            latest.generation_review_hash = review_hash(latest)
            latest.touch()

        _save_scoped_result(project.id, apply)
        for shot, caption, value in zip(shots, captions, values):
            shot.text, shot.prompt = caption.text, value


@app.post("/api/projects/{pid}/prompts")
async def api_project_prompts(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    shot_ref = payload.get("shot_ref", payload.get("shot_index"))

    async def work(token, update):
        proj = _load_project_or_404(pid)
        if not proj.shots:
            raise ValueError("请先分镜")
        _require_storyboard(proj)
        if shot_ref is None:
            indices = [i for i, shot in enumerate(proj.shots) if not shot.prompt.strip()]
            await _prepare_image_prompts(proj, indices, token, update)
        else:
            value = payload.get("narration")
            narration = (value.strip() or None) if isinstance(value, str) else None
            idx = _resolve_shot_index(proj, str(shot_ref))
            indices = [idx]
            await _prepare_image_prompts(proj, indices, token, update, narration=narration,
                                         reuse=not proj.shots[idx].prompt.strip())
        update(f"已补齐 {len(indices)} 镜画面提示词" if indices else "没有待补的画面提示词", percent=100)
        return {"project": _project_payload(_load_project_or_404(pid)), "prepared": len(indices)}

    rec = tasks.submit("prompts", work, project_id=pid, initial_message="正在生成分镜画面提示词…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


IMAGE_RESULT_FIELDS = ("image", "image_hash", "image_history", "style_snapshot", "prompt")
AUDIO_RESULT_FIELDS = ("audio", "audio_hash", "audio_history", "duration_us", "subtitles")


def _save_scoped_result(pid, apply):
    # Merge into a fresh snapshot; the store's version check also covers concurrent HTTP writes.
    for _ in range(4):
        latest = _load_project_or_404(pid)
        apply(latest)
        try:
            store.save(latest, preserve_conflict=False)
        except bridge.ProjectConflict:
            continue
        return latest
    raise bridge.ProjectConflict()


def _copy_shot_result(target, source, baseline, fields):
    for field in fields:
        setattr(target, field, copy.deepcopy(getattr(source, field)))
    if target.status == baseline.status:
        target.status = source.status


@app.post("/api/projects/{pid}/images")
async def api_project_images(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    shot_ref = payload.get("shot_ref", payload.get("shot_index"))
    requested_shot = initial.shots[_resolve_shot_index(initial, str(shot_ref))] if shot_ref is not None else None
    concurrency = max(1, min(4, int(payload.get("concurrency") or 2)))

    async def work(token, update):
        proj = _load_project_or_404(pid)
        baseline = {shot.id: copy.deepcopy(shot) for shot in proj.shots}
        inputs = bridge.material_inputs(proj)
        storyboard_input = (proj.working_text, proj.storyboard_text_hash)
        if not proj.shots:
            raise ValueError("请先分镜")
        _require_storyboard(proj)
        single = requested_shot is not None
        if single:
            idx = _resolve_shot_index(proj, requested_shot.id)
            shot = proj.shots[idx]
            if (shot.text, shot.reference) != (requested_shot.text, requested_shot.reference):
                raise ValueError("此镜文字或参考图已修改，请核对后重新提交")
            indices = [idx]
            if isinstance(payload.get("image_prompt"), str) and payload["image_prompt"].strip():
                prompt = payload["image_prompt"].strip()
                # A preceding batch may have filled a previously empty prompt.
                if shot.prompt not in (requested_shot.prompt, prompt) and (requested_shot.prompt or shot.image == requested_shot.image):
                    raise ValueError("此镜画面提示词已修改，请核对后重新提交")
                shot.prompt = prompt
        else:
            indices = material_plan(proj)["images"]
            if not indices:
                return {"project": _project_payload(proj), "errors": [], "generated": 0}

        img_cfg = get_image_profile(proj)
        ratios, resolutions = image_options(img_cfg, RATIOS)
        if proj.ratio not in ratios or proj.resolution not in resolutions:
            raise ValueError("当前绘图模型不支持项目的画面比例或清晰度，请先调整")
        size_for(img_cfg, proj.ratio, proj.resolution)

        missing_prompts = [i for i in indices if not proj.shots[i].prompt.strip()]
        await _prepare_image_prompts(proj, missing_prompts, token, update)
        for i in missing_prompts:
            shot = proj.shots[i]
            baseline[shot.id].prompt = shot.prompt

        style = prompts.style(proj.style_id, store.setting("custom_styles", []) or [])
        sem = asyncio.Semaphore(1 if single else concurrency)
        errors: list[str] = []
        done_count = 0
        retained = []
        total = len(indices)

        async def gen_one(i: int) -> None:
            nonlocal done_count
            async with sem:
                token.check()
                shot = proj.shots[i]
                update(
                    f"② 正在生成第 {i+1}/{len(proj.shots)} 镜图片（已完成 {done_count}/{total}）…",
                    stage=1, phase="image_render", work=(done_count, total, "镜"),
                    percent=20 + round(78 * done_count / max(1, total)),
                )
                def progress(message):
                    if message == "复用已完成图片，不重新提交生图请求":
                        bridge.record_cache_hit("image", img_cfg)
                    update(f"第 {i+1} 镜：{message}", stage=1)

                api = API(store, img_cfg, token, progress)
                composed = prompts.compose(shot.prompt, style)
                neg = style.get("negativePrompt", "")
                original = baseline[shot.id]

                def apply(latest):
                    target = next((item for item in latest.shots if item.id == shot.id), None)
                    if (target is None or (latest.working_text, latest.storyboard_text_hash) != storyboard_input
                            or bridge.input_fingerprint(target, "image", bridge.material_inputs(latest))
                            != bridge.input_fingerprint(original, "image", inputs)
                            or (target.image, target.image_hash, target.image_history)
                            != (original.image, original.image_hash, original.image_history)):
                        raise bridge.ProjectConflict()
                    _copy_shot_result(target, shot, original, IMAGE_RESULT_FIELDS)

                try:
                    try:
                        info = await api.image(
                            composed, neg, proj.ratio, proj.resolution,
                            store.project_dir(proj) / "images" / "original", proj.id + "/" + shot.id,
                            reference=shot.reference, force=single,
                        )
                    except ContentReviewRejected:
                        token.check()
                        update(f"第 {i+1} 镜触发内容审核，正在自动合规改写重绘…", stage=1)
                        safe_prompt = ""
                        used_deterministic = False
                        try:
                            llm_cfg = _get_project_llm_profile(proj)
                            llm_api = API(store, llm_cfg, token, progress)
                            safe_prompt = await llm_safety_rewrite(llm_api, shot.prompt, f"{proj.id}/{shot.id}/safety")
                        except Exception:
                            safe_prompt = ""
                        if not safe_prompt or safe_prompt.strip() == shot.prompt.strip():
                            safe_prompt = neutralize_for_content_review(shot.prompt)
                            used_deterministic = True
                        try:
                            info = await api.image(
                                prompts.compose(safe_prompt, style), neg, proj.ratio, proj.resolution,
                                store.project_dir(proj) / "images" / "original", proj.id + "/" + shot.id,
                                reference=shot.reference, force=True,
                            )
                        except ContentReviewRejected:
                            if used_deterministic:
                                raise
                            token.check()
                            safe_prompt = neutralize_for_content_review(safe_prompt)
                            info = await api.image(
                                prompts.compose(safe_prompt, style), neg, proj.ratio, proj.resolution,
                                store.project_dir(proj) / "images" / "original", proj.id + "/" + shot.id,
                                reference=shot.reference, force=True,
                            )
                        shot.prompt = safe_prompt
                        info["safety_rewritten"] = True
                except bridge.Cancelled:
                    raise
                except Exception as exc:
                    shot.status = "生图失败"
                    token.check()
                    try:
                        _save_scoped_result(pid, apply)
                    except bridge.ProjectConflict:
                        pass
                    errors.append(f"第 {i+1} 镜：{exc}")
                    return
                else:
                    info.update(
                        style_snapshot=copy.deepcopy(style), prompt=shot.prompt,
                        ratio=proj.ratio, resolution=proj.resolution,
                        studio_input_hash=bridge.input_fingerprint(shot, "image", inputs),
                    )
                    shot.image = info["path"]
                    info["image_quality"] = image_resolution_metadata(shot.image, proj, shot)
                    shot.image_hash = info["input_hash"]
                    shot.style_snapshot = copy.deepcopy(style)
                    shot.image_history.append(info)
                    shot.status = "图片已完成"
                    if token.event.is_set():
                        bridge.preserve_task_candidate(proj, shot.id)
                        token.check()
                    try:
                        _save_scoped_result(pid, apply)
                    except bridge.ProjectConflict:
                        bridge.preserve_task_candidate(proj, shot.id)
                        retained.append(i + 1)
                finally:
                    done_count += 1
                    update(
                        f"已处理 {done_count}/{total} 镜",
                        stage=1, phase="image_render", work=(done_count, total, "镜"),
                        percent=20 + round(78 * done_count / max(1, total)),
                    )

        outcomes = await asyncio.gather(*(gen_one(i) for i in indices), return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome
        if len(errors) == total:
            raise ValueError("；".join(errors))
        generated = total - len(errors) - len(retained)
        message = f"已写入 {generated} 镜图片"
        if retained:
            message += f"，{len(retained)} 镜已保留，请查看待采纳素材"
        if errors:
            message += f"，{len(errors)} 镜生成失败"
        update(message, stage=2, percent=100, phase="image_write", work=(generated, total, "镜"))
        return {"project": _project_payload(_load_project_or_404(pid)), "errors": errors,
                "generated": generated, "retained": retained}

    operation = requested_shot.id if requested_shot else "batch"
    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("images", work, project_id=pid, lane="images", operation=operation, phase="prepare",
                       initial_message="正在生成分镜图片…", duplicate_policy=dup_policy)
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/shots/{shot_ref}/upload-image")
async def api_upload_shot_image(
    pid: str, shot_ref: str, file: UploadFile = File(...)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    suffix = Path(file.filename or "upload.png").suffix.lower() or ".png"
    raw = await file.read()
    with tempfile.TemporaryDirectory(prefix="bv_up_img_") as td:
        tmp_path = Path(td) / f"upload{suffix}"
        tmp_path.write_bytes(raw)
        dest = managed_copy(tmp_path, store.project_dir(p) / "images" / "imported", kind="image")
    shot = p.shots[shot_idx]
    shot.image = dest
    shot.image_hash = digest(raw)
    shot.image_history.append(
        {
            "path": dest,
            "source": "manual_upload",
            "created": now(),
            "image_quality": image_resolution_metadata(dest, p, shot),
        }
    )
    shot.status = "已导入图片"
    p.touch()
    store.save(p)
    return {"project": _project_payload(p)}


@app.post("/api/projects/{pid}/shots/{shot_ref}/upload-audio")
async def api_upload_shot_audio(
    pid: str, shot_ref: str, file: UploadFile = File(...), background: bool = Form(False)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    original = copy.deepcopy(p.shots[shot_idx])
    suffix = Path(file.filename or "upload.mp3").suffix.lower() or ".mp3"
    raw = await file.read()
    async def work(token, update):
        token.check()
        update("正在读取音频并测量时长", phase="audio_process")
        with tempfile.TemporaryDirectory(prefix="bv_up_aud_") as td:
            tmp_path = Path(td) / f"upload{suffix}"
            await asyncio.to_thread(tmp_path.write_bytes, raw)
            dest = await asyncio.to_thread(managed_copy, tmp_path, store.project_dir(p) / "audio" / "imported", kind="audio")
        token.check()
        dur_us = await asyncio.to_thread(audio_duration, dest)
        token.check()
        shot = p.shots[shot_idx]
        shot.audio = dest
        shot.duration_us = dur_us
        shot.audio_hash = digest(raw)
        shot.subtitles = []
        if shot.text.strip():
            shot.subtitles = [
                {
                    "id": uid(),
                    "start_us": 0,
                    "end_us": dur_us,
                    "text": shot.text.strip(),
                    "provenance": "manual",
                }
            ]
        shot.audio_history.append(
            {
                "path": dest,
                "duration_us": dur_us,
                "subtitles": copy.deepcopy(shot.subtitles),
                "source": "manual_upload",
                "created": now(),
            }
        )
        shot.status = "已导入配音"
        def apply(latest):
            target = next((item for item in latest.shots if item.id == original.id), None)
            if (target is None or target.text != original.text
                    or any(getattr(target, field) != getattr(original, field) for field in AUDIO_RESULT_FIELDS)):
                raise bridge.ProjectConflict()
            _copy_shot_result(target, shot, original, AUDIO_RESULT_FIELDS)

        update("正在写入本镜音频和时长", phase="write")
        saved = _save_scoped_result(pid, apply)
        update("已导入本镜音频", phase="write")
        return {"project": _project_payload(saved)}

    if background:
        rec = tasks.submit("audio_import", work, project_id=pid, lane="audio", operation=original.id,
                           phase="audio_process", initial_message="音频已上传，准备导入本镜…")
        return {"task_id": rec["id"], "status": rec["status"], "task": rec}
    return await work(bridge.CancelToken(), lambda *_args, **_kwargs: None)


@app.post("/api/projects/{pid}/shots/{shot_ref}/restore-history")
def api_restore_shot_history(
    pid: str, shot_ref: str, payload: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    kind = str(payload.get("kind") or "").strip()
    path = str(payload.get("path") or payload.get("image_path") or "").strip()
    if not path or not _managed_file(path, "projects"):
        raise HTTPException(status_code=404, detail="历史素材文件不存在")
    shot = p.shots[shot_idx]
    if kind in ("image", "audio"):
        history = getattr(shot, kind + "_history")
        if not any(isinstance(item, dict) and item.get("path") == path for item in history):
            raise HTTPException(status_code=404, detail="这份素材不在当前镜头的历史中")
    if kind == "image":
        matched = next(h for h in reversed(shot.image_history) if isinstance(h, dict) and h.get("path") == path)
        shot.image = path
        shot.image_hash = str(matched.get("input_hash") or "")
        shot.style_snapshot = copy.deepcopy(matched.get("style_snapshot") or {})
        shot.status = "已恢复历史图片"
    elif kind == "audio":
        shot.audio = path
        matched = next((h for h in reversed(shot.audio_history) if h.get("path") == path), None)
        if matched and matched.get("duration_us"):
            shot.duration_us = int(matched["duration_us"])
        else:
            shot.duration_us = audio_duration(path)
        if matched and isinstance(matched.get("subtitles"), list):
            shot.subtitles = copy.deepcopy(matched["subtitles"])
        else:
            shot.subtitles = []
        shot.audio_hash = str((matched or {}).get("input_hash") or "")
        shot.status = "已恢复历史配音"
    else:
        raise HTTPException(status_code=400, detail="kind 必须为 image 或 audio")
    p.touch()
    store.save(p)
    return {"project": _project_payload(p)}


@app.post("/api/projects/{pid}/shots/{shot_ref}/accept-material")
def api_accept_material(pid: str, shot_ref: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    shot = project.shots[_resolve_shot_index(project, shot_ref)]
    kind = payload.get("kind")
    if kind not in ("image", "audio") or not _managed_file(getattr(shot, kind), "projects"):
        raise HTTPException(status_code=400, detail="请先选择当前镜头可用的素材")
    bridge.remember_material_inputs(project)
    bridge.material_entry(shot, kind)["studio_accepted_hash"] = bridge.input_fingerprint(shot, kind, bridge.material_inputs(project))
    store.save(project)
    return {"project": _project_payload(project)}


# ─────────────────────────────────────────────────────────────────────────────
# Cover Extract & Generate
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/projects/{pid}/cover/extract")
async def api_cover_extract(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    raw_style = str(payload.get("style_key") or payload.get("layout_style") or "paper_ink").strip()
    style_key = _resolve_cover_style_key(raw_style)
    main_title = str(payload.get("main_title") or "").strip()

    async def work(token, update):
        proj = store.load(pid)
        full_copy = (proj.working_text or proj.original_text or "").strip()
        if not full_copy:
            raise ValueError("当前项目没有文案内容，请先填写或识别文案")
        cfg = _get_project_llm_profile(proj)
        proj_style = project_style(proj, prompts, store)
        style_info = next((item for item in COVER_STYLES if item[0] == style_key), COVER_STYLES[0])
        fixed_title = main_title or proj.cover_title or proj.title
        sys_prompt = (
            "你是短视频封面策划师。请根据用户提供的完整视频文案写一句副标题，并提炼封面画面内容。\n"
            f"已有主标题（保持原样，仅供参考）：{fixed_title}\n"
            f"当前项目画风：{proj_style.get('name', '默认')}（{proj_style.get('positivePrompt', '')[:120]}）\n"
            f"参考排版风格：{style_info[1]}（{style_info[2]}）\n"
            "副标题用10～18字补充主标题，依据原文。画面描述用80～140字说明主体、场景、构图与光影，"
            "贴合正文和画风，画面描述里不写标题、播放按钮、博主名或水印。\n"
            '只返回 JSON 对象 {"subtitle":"副标题","scene":"画面内容"}。'
        )
        update("正在根据全文文案提取封面方案…", stage=0, percent=30, phase="cover_extract")
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        raw = await api.llm(sys_prompt, full_copy, proj.id + "/cover_prompt")
        text = str(raw or "").strip()
        try:
            parsed = json.loads(text[text.index("{"):text.rindex("}") + 1])
            subtitle, scene = parsed.get("subtitle"), parsed.get("scene")
            if not all(isinstance(value, str) and value.strip() for value in (subtitle, scene)):
                raise ValueError()
        except (ValueError, AttributeError) as exc:
            raise ValueError("AI 返回的副标题或画面内容不完整，请重新提取") from exc
        update("已提取副标题和画面内容", stage=1, percent=100)
        return {"subtitle": subtitle.strip(), "scene": scene.strip(), "visual_prompt": scene.strip()}

    rec = tasks.submit("cover_extract", work, project_id=pid, lane="cover-extract",
                       initial_message="正在提取副标题和画面内容…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


COVER_NEGATIVE_PROMPT = (
    "play button, video play icon, triangle play symbol, watermark, blogger handle, "
    "username, UI overlay, blurry text, garbled Chinese characters"
)


def _cover_generation_options(proj, payload):
    prompt_text = str(payload.get("prompt") or "").strip()
    raw_style = str(payload.get("style_key") or payload.get("layout_style") or "paper_ink").strip()
    style_key = _resolve_cover_style_key(raw_style)
    main_title = str(payload.get("main_title") or payload.get("cover_title") or payload.get("title") or "").strip()
    subtitle = str(payload.get("subtitle") or "").strip()
    episode_tag = str(payload.get("episode_tag") or payload.get("tag") or "").strip()
    visual_prompt = str(payload.get("visual_prompt") or payload.get("scene") or "").strip()
    ratio = str(payload.get("ratio") or proj.ratio or "9:16").strip()
    resolution = str(payload.get("resolution") or "2K").strip()

    eff_title = _format_cover_title_lines(main_title or proj.cover_title or proj.title or "精彩好书推荐")
    scene_desc = visual_prompt
    if not prompt_text and not scene_desc:
        snippet = (proj.working_text or proj.original_text or proj.title or "")[:160].replace("\n", " ")
        scene_desc = f"围绕主题「{eff_title.replace(chr(10), ' ')}」打造极具视觉冲击力的电影级大片场景，细节契合内容：{snippet}"
    base_prompt = prompt_text or _build_cover_prompt(proj, scene_desc, style_key, eff_title, subtitle, episode_tag)

    cfg = get_image_profile(proj)
    if "image_text" not in bridge.declared_models(get_profile_by_id(cfg["id"])).get(cfg.get("model"), []):
        raise ValueError("当前绘图模型未声明带字封面能力，请在供应商设置中选择支持该能力的模型")
    style_prefix = str(project_style(proj, prompts, store).get("prefix") or "").strip()
    prompt = cover_request_prompt(f"{base_prompt}\n视觉质感参考：{style_prefix}" if style_prefix else base_prompt)
    preview = {"prompt": prompt, "negative_prompt": COVER_NEGATIVE_PROMPT}
    provider = cfg["provider"]
    if provider in {"ark", "apimart", "neko", "openai"}:
        preview = {"prompt": f"{prompt}\n避免：{COVER_NEGATIVE_PROMPT}", "negative_prompt": ""}
    elif provider == "stepfun" and float(cfg.get("cfg_scale", 1.0)) <= 1:
        preview["negative_prompt"] = ""
    preview["signature"] = digest([preview, cfg["id"], cfg["model"], ratio, resolution])
    config = {"main_title": eff_title, "subtitle": subtitle, "episode_tag": episode_tag, "visual_prompt": visual_prompt,
              "ratio": ratio, "resolution": resolution, "layout_style": COVER_STYLE_KEY_TO_NAME[style_key],
              "prompt": base_prompt, "model": cfg["model"]}
    return config, cfg, prompt, preview


@app.post("/api/projects/{pid}/cover/prompt-preview")
def api_cover_prompt_preview(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    try:
        _, _, _, preview = _cover_generation_options(proj, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return preview


@app.post("/api/projects/{pid}/cover/generate")
async def api_cover_generate(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        state = _cover_state(proj)
        config, cfg, prompt, preview = _cover_generation_options(proj, payload)
        if payload.get("preview_signature") and payload["preview_signature"] != preview["signature"]:
            raise ValueError("封面提示词已变化，请重新查看后再生成")
        cover_dir = store.project_dir(proj) / "cover"
        update("已整理排版和提示词，等待模型生成封面", stage=0, percent=30, phase="cover_render")
        api = CoverImageAPI(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        info = await api.image(
            prompt,
            COVER_NEGATIVE_PROMPT,
            config["ratio"],
            config["resolution"],
            cover_dir,
            proj.id + "/cover",
            force=True,
        )
        cover_path = Path(info["path"]).resolve()
        if not cover_path.is_file() or not cover_path.is_relative_to(cover_dir.resolve()):
            raise ValueError("生成结果未保存在项目封面目录")
        update("封面已生成，正在写入项目", phase="cover_write")
        revision = uid()
        state["history"].append({"id": revision, "path": str(cover_path), "created": now(), "config": config})
        state["active"] = revision
        proj._pending_studio_settings = {"studio_cover": state}
        if token.event.is_set():
            bridge.preserve_task_candidate(proj)
            token.check()
        proj.touch()
        store.save(proj)
        update("封面图生成完成", stage=1, percent=100)
        return {
            "path": str(cover_path),
            "cover_image": str(cover_path),
            "image_url": str(cover_path),
            "prompt": preview["prompt"],
            "project": _project_payload(proj),
        }

    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("cover_generate", work, project_id=pid, operation="cover",
                       initial_message="正在生成封面图…", duplicate_policy=dup_policy)
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.put("/api/projects/{pid}/cover/selection")
def api_choose_cover(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    state = _cover_state(project)
    if "cover_id" in payload:
        candidate = next((item for item in state["history"] if item.get("id") == payload["cover_id"]), None)
        if not candidate or not _managed_file(candidate["path"], "projects"):
            raise HTTPException(status_code=404, detail="封面文件不可用")
        state["active"] = candidate["id"]
    if "first_frame" in payload:
        if type(payload["first_frame"]) is not bool:
            raise HTTPException(status_code=400, detail="首帧开关无效")
        if payload["first_frame"] and not state["active"]:
            raise HTTPException(status_code=400, detail="请先选择可用封面")
        state["first_frame"] = payload["first_frame"]
    project._pending_studio_settings = {"studio_cover": state}
    store.save(project)
    return {"project": _project_payload(project)}


# ─────────────────────────────────────────────────────────────────────────────
# Audio TTS, Preview Frame, Jianying Export
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/projects/{pid}/audio/tts")
async def api_project_tts(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    shot_ref = payload.get("shot_ref", payload.get("shot_index"))
    if shot_ref is not None:
        shot_ref = initial.shots[_resolve_shot_index(initial, str(shot_ref))].id

    async def work(token, update):
        proj = _load_project_or_404(pid)
        if not proj.shots:
            raise ValueError("请先分镜")
        _require_storyboard(proj)
        single = shot_ref is not None
        if single:
            idx = _resolve_shot_index(proj, str(shot_ref))
            indices = [idx]
        else:
            indices = material_plan(proj)["audio"]
            if not indices:
                return {"project": _project_payload(proj), "errors": [], "generated": 0}

        cfg = get_tts_profile(proj)
        def progress(message):
            if message.startswith("复用已经完成的第 "):
                bridge.record_cache_hit("tts", cfg)
            update(message, stage=0)

        api = API(store, cfg, token, progress)
        errors: list[str] = []
        total = len(indices)
        completed = 0
        for pos, i in enumerate(indices, 1):
            token.check()
            s = proj.shots[i]
            update(
                f"正在生成第 {i + 1} 镜配音",
                stage=0, phase="tts_render", work=(completed, total, "镜"),
                percent=round(95 * (pos - 1) / max(1, total)),
            )
            try:
                try:
                    info = await api.synthesize(
                        s.text,
                        proj.voice_id,
                        proj.speed,
                        store.project_dir(proj) / "audio",
                        proj.id + "/" + s.id,
                        force=single,
                    )
                except SpeechContentReviewRejected:
                    token.check()
                    update(f"第 {i + 1} 镜触发语音审核，正在自动合规化配音…", stage=0)
                    safe_text = ""
                    try:
                        llm_cfg = _get_project_llm_profile(proj)
                        llm_api = API(store, llm_cfg, token, progress)
                        safe_text = await llm_tts_safety_rewrite(llm_api, s.text, f"{proj.id}/{s.id}/tts-safety")
                    except Exception:
                        safe_text = ""
                    if not safe_text or safe_text.strip() == s.text.strip():
                        safe_text = neutralize_for_tts_review(s.text)
                    try:
                        info = await api.synthesize(
                            safe_text,
                            proj.voice_id,
                            proj.speed,
                            store.project_dir(proj) / "audio",
                            proj.id + "/" + s.id,
                            force=True,
                        )
                    except SpeechContentReviewRejected:
                        token.check()
                        strict_text = neutralize_for_tts_review(s.text, strict=True)
                        info = await api.synthesize(
                            strict_text,
                            proj.voice_id,
                            proj.speed,
                            store.project_dir(proj) / "audio",
                            proj.id + "/" + s.id,
                            force=True,
                        )
                    info["tts_safety_rewritten"] = True
                update(f"正在整理第 {i + 1} 镜的音频和字幕", phase="audio_process", work=(completed, total, "镜"))
                s.audio = info["path"]
                s.duration_us = info["duration_us"]
                subs = info.get("subtitles") or []
                if not subs and s.text.strip():
                    from app.whisper_asr import split_caption_text
                    parts = split_caption_text(s.text.strip(), max(6, int(proj.subtitle_max_chars or 9)))
                    if s.duration_us <= 0:
                        raise ValueError("配音时长无效")
                    if s.duration_us < len(parts) * 1000:
                        parts = [s.text.strip()]
                    total_chars = max(1, sum(len(pt) for pt in parts))
                    cur_us = 0
                    consumed_chars = 0
                    subs = []
                    for idx_pt, pt in enumerate(parts):
                        consumed_chars += len(pt)
                        ed_us = s.duration_us if idx_pt == len(parts) - 1 else round(s.duration_us * consumed_chars / total_chars)
                        subs.append(
                            {
                                "id": uid(),
                                "start_us": cur_us,
                                "end_us": ed_us,
                                "text": pt,
                                "provenance": "tts_auto",
                            }
                        )
                        cur_us = ed_us
                s.subtitles = subs
                s.audio_hash = info["input_hash"]
                s.audio_history.append({**info, "source": "tts"})
                s.status = "配音已完成"
                if token.event.is_set():
                    bridge.remember_material_inputs(proj)
                    bridge.preserve_task_candidate(proj)
                    token.check()
                update(f"正在写入第 {i + 1} 镜配音和字幕", phase="write", work=(completed, total, "镜"))
                proj.touch()
                store.save(proj)
                completed += 1
                update(f"第 {i + 1} 镜已写入", work=(completed, total, "镜"))
            except (bridge.Cancelled, bridge.ProjectConflict):
                raise
            except Exception as exc:
                s.status = "配音失败"
                store.save(proj)
                errors.append(f"第 {i+1} 镜：{exc}")

        if len(errors) == total:
            raise ValueError("；".join(errors))
        update(f"已写入 {completed}/{total} 镜" + (f"，{len(errors)} 镜失败" if errors else ""),
               stage=1, percent=100, work=(completed, total, "镜"))
        return {"project": _project_payload(proj), "errors": errors, "generated": total - len(errors)}

    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("tts", work, project_id=pid, phase="prepare", operation=shot_ref or "batch",
                       initial_message="正在读取旁白和配音设置…", duplicate_policy=dup_policy)
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/preview-frame")
def api_preview_frame(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> Response:
    p = copy.deepcopy(_load_project_or_404(pid))
    # Apply temporary preview overrides if passed from frontend so live preview reacts immediately
    for fld in (
        "subtitle_preset",
        "subtitle_font",
        "subtitle_size",
        "subtitle_y",
        "subtitle_color",
        "subtitle_bold",
        "subtitle_border_width",
        "subtitle_background",
        "subtitle_background_color",
        "subtitle_background_alpha",
        "subtitle_single_line",
        "subtitle_max_chars",
        "hook_title",
        "title_template_version",
        "cover_title",
        "hook_title_enabled",
        "person_name",
        "person_name_enabled",
        "disclaimer_text",
        "disclaimer_enabled",
    ):
        if fld in payload and payload[fld] is not None:
            setattr(p, fld, payload[fld])
    shot_idx = int(payload.get("shot_index") or 0)
    cue_idx = int(payload.get("cue_index") or 0)
    w, h = int(p.width or 1080), int(p.height or 1920)
    factor = 640 / max(w, h)
    canvas = (max(1, round(w * factor)), max(1, round(h * factor)))

    from PIL import Image

    frame_us = 0
    if p.shots and 0 <= shot_idx < len(p.shots):
        frame_us = sum(shot.duration_us for shot in p.shots[:shot_idx])
        shot = p.shots[shot_idx]
        if shot.image and Path(shot.image).is_file():
            frame = compose_frame(shot, canvas, 0.0, p, shot_idx)
        else:
            frame = Image.new("RGB", canvas, "#141821")
        laid_out = layout_subtitles(p, shot.subtitles) if shot.subtitles else []
        if laid_out and 0 <= cue_idx < len(laid_out):
            caption = laid_out[cue_idx]["text"]
            frame_us += laid_out[cue_idx]["start_us"]
        elif laid_out:
            caption = laid_out[0]["text"]
        else:
            caption = (shot.text or "").strip()[: max(4, p.subtitle_max_chars)]
    else:
        frame = Image.new("RGB", canvas, "#141821")
        caption = "字幕效果预览示例"

    total_us = sum(shot.duration_us for shot in p.shots) or 2_000_000
    rendered = overlay_project_titles(overlay_subtitle(frame, p, caption), p, frame_us, total_us)
    buf = io.BytesIO()
    rendered.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


@app.post("/api/projects/{pid}/export")
async def api_project_export(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    draft_root = str(payload.get("draft_root") or store.setting("draft_root", "") or (store.root / "drafts")).strip()

    async def work(token, update):
        proj = store.load(pid)
        if not draft_root:
            raise ValueError("请先在系统设置中配置剪映草稿根目录")
        if issues := [*getattr(proj, "_structure_warnings", []), *project_issues(proj)]:
            raise ProjectDataError("；".join(issues))
        if bridge.stale_materials(proj):
            raise ValueError("部分镜头素材对应的输入已变更，请先确认沿用或重新生成")
        cover = _selected_cover(proj)
        export_hash = _studio_draft_hash(proj)
        if (proj.bgm_mode == "auto_reference" or (proj.bgm_mode == "custom" and proj.bgm)) and proj.bgm_volume == 0:
            raise ValueError("配乐增益为 0，请调高增益或选择不加背景音乐")
        if proj.bgm_mode == "custom" and not _file_exists(proj.bgm):
            raise ValueError("自定义背景音乐不可用，请重新上传或切换配乐模式")
        update("正在校验素材并打包剪映草稿…", stage=0, percent=15)

        def report_export(message):
            token.check()
            update(str(message), stage=1, percent=60)

        def _run_export():
            # Disabled BGM must not validate or copy a legacy source path.
            export_project = copy.deepcopy(proj)
            if export_project.dynamics_template is not None:
                export_project.dynamics_template = _sanitize_dynamics_template(export_project.dynamics_template)
            if export_project.bgm_mode != "custom":
                export_project.bgm = ""
            result = build_draft(
                export_project,
                draft_root,
                progress=report_export,
            )
            if cover:
                result["cover_first_frame_us"] = prepend_cover_frame(result["path"], cover, export_project)
            return result

        out = await asyncio.to_thread(_run_export)
        export_path = out["path"]
        out["content_hash"] = export_hash
        token.check()
        latest = store.load(pid)
        latest.exports.append({**out, "created": now()})
        store.save(latest)
        update("剪映草稿导出成功", stage=2, percent=100)
        return {"export_path": export_path, "project": _project_payload(latest)}

    rec = tasks.submit("export", work, project_id=pid, initial_message="正在导出剪映草稿…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/bgm")
async def api_upload_project_bgm(pid: str, file: UploadFile = File(...), updated: str = Form(...)):
    project = _load_project_or_404(pid)
    if updated != project.updated:
        raise bridge.ProjectConflict()
    filename = Path(file.filename or "").name
    suffix = Path(filename).suffix.lower()
    if suffix not in BGM_EXTENSIONS:
        raise HTTPException(status_code=400, detail="请选择 MP3、WAV、M4A、AAC、FLAC 或 OGG 音频")
    folder = store.project_dir(project) / "bgm"
    received = folder / "incoming"
    received.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uid()}-{filename}"
    partial = received / target.name
    with partial.open("xb") as out:
        while chunk := await file.read(1024 * 1024):
            out.write(chunk)
    try:
        if await asyncio.to_thread(audio_duration, str(partial)) <= 0:
            raise ValueError("空音频")
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="背景音乐无法解码") from exc
    partial.replace(target)
    project.bgm = str(target)
    project.bgm_mode = "custom"
    store.save(project)
    return {"project": _project_payload(project)}


@app.put("/api/projects/{pid}/bgm")
def api_select_project_bgm(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    path = _managed_file(str(payload.get("path") or ""), "projects")
    if not path or not path.is_relative_to(store.project_dir(project).resolve() / "bgm") or path.suffix.lower() not in BGM_EXTENSIONS:
        raise HTTPException(status_code=400, detail="请选择本项目上传的可用配乐")
    try:
        if audio_duration(str(path)) <= 0:
            raise ValueError("空音频")
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="背景音乐无法解码") from exc
    project.bgm = str(path)
    project.bgm_mode = "custom"
    store.save(project)
    return {"project": _project_payload(project)}


# ─────────────────────────────────────────────────────────────────────────────
# Local GPU Whisper ASR & Subtitle Calibration / Alignment
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/whisper/health")
async def api_whisper_health() -> dict[str, Any]:
    url = str(store.setting("whisper_url", DEFAULT_WHISPER_URL) or DEFAULT_WHISPER_URL)
    try:
        res = await check_whisper_server(url)
        models = res.get("models") or []
        return {
            "ok": bool(res.get("ok")),
            "url": res.get("url") or url,
            "models_count": len(models),
            "models": models,
        }
    except Exception as exc:
        return {
            "ok": False,
            "url": url,
            "models_count": 0,
            "models": [],
            "error": str(exc),
        }


@app.post("/api/whisper/transcribe")
async def api_whisper_transcribe(
    file: UploadFile = File(...),
    model: str = Form(""),
    language: str = Form("zh"),
    max_chars: int = Form(9),
    single_line: bool = Form(True),
    strip_punct: bool = Form(True),
    cal_mode: str = Form("none"),
    ref_text: str = Form(""),
    llm_profile_id: str = Form(""),
    llm_model: str = Form(""),
    project_id: str = Form(""),
    merge_short_sec: float = Form(0),
) -> dict[str, Any]:
    uploads_dir = store.root / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    orig_name = Path(file.filename or "audio.mp3").name
    safe_name = f"{uid()[:10]}_{orig_name}"
    saved_path = uploads_dir / safe_name
    raw_bytes = await file.read()
    saved_path.write_bytes(raw_bytes)

    whisper_url = str(store.setting("whisper_url", DEFAULT_WHISPER_URL) or DEFAULT_WHISPER_URL)
    whisper_model = str(model or store.setting("whisper_model", DEFAULT_WHISPER_MODEL) or DEFAULT_WHISPER_MODEL)

    async def work(token, update):
        def step_cb(stage: int, pct: int, msg: str) -> None:
            token.check()
            phase = ("prepare_audio", "recognize", "audio_process", "calibrate", "write")[min(stage, 4)]
            update(msg.replace("RTX 3060", "本地服务"), stage=stage, percent=pct, phase=phase)

        asr_result = await transcribe_local_whisper_chunked(
            saved_path,
            base_url=whisper_url,
            model=whisper_model,
            language=language or "zh",
            token=token,
            step_cb=step_cb,
        )
        token.check()
        cues = build_ruled_cues(
            asr_result,
            max_chars=max(4, min(24, int(max_chars))),
            single_line=bool(single_line),
            strip_punct=bool(strip_punct),
        )
        minimum = int(round(max(0.0, min(3.0, merge_short_sec)) * 1_000_000))
        if minimum:
            merged: list[dict[str, Any]] = []
            for cue in cues:
                duration = cue["end_us"] - cue["start_us"]
                previous = merged[-1] if merged else None
                if previous and cue["start_us"] - previous["end_us"] <= 200_000:
                    combined = previous["text"] + " " + cue["text"]
                    previous_duration = previous["end_us"] - previous["start_us"]
                    if min(duration, previous_duration) < minimum and len(combined) <= max(4, min(24, max_chars)):
                        previous.update(text=combined, end_us=cue["end_us"])
                        continue
                merged.append(dict(cue))
            cues = merged

        effective_ref = (ref_text or "").strip()
        if not effective_ref and project_id:
            try:
                proj = store.load(project_id)
                effective_ref = (proj.working_text or proj.original_text or "").strip()
            except Exception:
                pass

        cal_changed = 0
        if cal_mode == "local" and effective_ref:
            cues, cal_changed = await asyncio.to_thread(
                calibrate_cues_local,
                cues,
                effective_ref,
                strip_punct=bool(strip_punct),
                step_cb=step_cb,
            )
        elif cal_mode == "llm":
            if llm_profile_id:
                llm_cfg = get_profile_by_id(llm_profile_id, "llm")
            else:
                llm_cfg = get_profile("llm")
            if llm_model and llm_model.strip():
                llm_cfg["model"] = llm_model.strip()
            cues, cal_changed = await calibrate_cues_llm(
                store,
                llm_cfg,
                cues,
                effective_ref,
                strip_punct=bool(strip_punct),
                token=token,
                step_cb=step_cb,
            )

        srt = format_srt(cues)
        store.lab_add("subtitle", saved_path, {"cues": cues, "source": {
            "filename": orig_name, "model": whisper_model, "language": language, "max_chars": max_chars,
            "merge_short_sec": merge_short_sec, "calibration": cal_mode,
        }})
        update(f"识别完成：共 {len(cues)} 条字幕（校准修正 {cal_changed} 条）", stage=4, percent=100)
        return {
            "src_path": str(saved_path),
            "text": asr_result.get("text", ""),
            "duration_us": int(asr_result.get("duration_us") or 0),
            "cues": cues,
            "words_count": len(asr_result.get("words") or []),
            "cal_changed": cal_changed,
            "srt": srt,
            "asr_result": asr_result,
        }

    rec = tasks.submit("whisper_transcribe", work, phase="prepare_audio", initial_message="准备本地 Whisper 语音识别…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/whisper/calibrate")
async def api_whisper_calibrate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    cues = payload.get("cues") or []
    mode = str(payload.get("mode") or "local").strip()
    ref_text = str(payload.get("ref_text") or "").strip()
    strip_punct = bool(payload.get("strip_punct", True))
    llm_profile_id = str(payload.get("llm_profile_id") or "").strip()
    llm_model = str(payload.get("llm_model") or "").strip()

    async def work(token, update):
        def step_cb(stage: int, pct: int, msg: str) -> None:
            update(msg, stage=stage, percent=pct)

        if mode == "none":
            new_cues, changed = cues, 0
        elif mode == "llm":
            llm_cfg = get_profile_by_id(llm_profile_id, "llm") if llm_profile_id else get_profile("llm")
            if llm_model:
                llm_cfg["model"] = llm_model
            new_cues, changed = await calibrate_cues_llm(
                store,
                llm_cfg,
                cues,
                ref_text,
                strip_punct=strip_punct,
                token=token,
                step_cb=step_cb,
            )
        else:
            new_cues, changed = await asyncio.to_thread(
                calibrate_cues_local,
                cues,
                ref_text,
                strip_punct=strip_punct,
                step_cb=step_cb,
            )
        srt = format_srt(new_cues)
        update(f"字幕校准完成：共修正 {changed}/{len(new_cues)} 条", stage=4, percent=100)
        return {"cues": new_cues, "cal_changed": changed, "srt": srt}

    rec = tasks.submit("whisper_calibrate", work, phase="calibrate", initial_message="正在校准字幕…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/whisper/align-preview")
def api_whisper_align_preview(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project_id = str(payload.get("project_id") or "").strip()
    asr_result = payload.get("asr_result") or {}
    cues = payload.get("cues") or []
    max_shots = int(payload.get("max_shots") or 20)
    proj = _load_project_or_404(project_id)
    create_new = not bool(proj.shots)
    if create_new:
        plan = build_shots_from_cues(asr_result, cues, max_shots=max_shots)
    else:
        plan = plan_shot_alignment(asr_result, cues, proj.shots)
    return {"create_new": create_new, "plan": plan}


def _alignment_input(project):
    return digest([
        project.original_text, project.working_text,
        [(shot.id, shot.text, shot.source_range, *(getattr(shot, field) for field in AUDIO_RESULT_FIELDS))
         for shot in project.shots],
    ])


@app.post("/api/whisper/align-apply")
async def api_whisper_align_apply(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _submit_alignment(payload)


def _alignment_step_progress(update, total):
    started = 0

    def report(stage, percent, _message):
        nonlocal started
        if stage == 2:
            started += 1
            update(f"正在切分第 {started}/{total} 镜音频", stage=stage, percent=percent,
                   phase="cut", work=(started - 1, total, "镜"))
        else:
            update(f"已切分 {started}/{total} 镜", stage=2, phase="cut", work=(started, total, "镜"))

    return report


async def _submit_alignment(payload, preview_input=None):
    project_id = str(payload.get("project_id") or "").strip()
    src_path = str(payload.get("src_path") or "").strip()
    plan = payload.get("plan") or []
    full_text = str(payload.get("full_text") or "").strip()
    initial = _load_project_or_404(project_id)
    alignment_input = _alignment_input(initial)
    if preview_input and preview_input != alignment_input:
        raise HTTPException(status_code=409, detail="分镜文案、顺序或录音字幕已变化，请重新识别对齐")
    if not preview_input and payload.get("project_updated") and payload["project_updated"] != initial.updated:
        raise bridge.ProjectConflict()
    if not src_path or not _managed_file(src_path, "uploads"):
        raise HTTPException(status_code=400, detail="原始音视频文件不存在，请重新上传识别")
    if not plan:
        raise HTTPException(status_code=400, detail="没有可应用的对齐区间")
    if not isinstance(plan, list) or any(not isinstance(row, dict) for row in plan):
        raise HTTPException(status_code=400, detail="对齐计划必须为镜头列表")
    if initial.shots and len(plan) != len(initial.shots):
        raise HTTPException(status_code=400, detail="对齐计划与当前镜头数量不符，请重新预览")
    source_duration = await asyncio.to_thread(audio_duration, src_path)
    previous_end = 0
    for index, row in enumerate(plan):
        start, end = row.get("start_us"), row.get("end_us")
        if (type(row.get("index")) is not int or row["index"] != index
                or type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= source_duration):
            raise HTTPException(status_code=400, detail=f"第 {index+1} 镜序号或音频区间无效，请重新预览")
        previous_end = end

    async def work(token, update):
        proj = _load_project_or_404(project_id)

        def check_input(latest):
            if _alignment_input(latest) != alignment_input:
                raise HTTPException(status_code=409, detail="分镜文案、顺序或录音字幕已变化，请重新识别对齐")

        check_input(proj)
        original = copy.deepcopy(proj.shots)

        step_cb = _alignment_step_progress(update, len(plan))

        applied = await asyncio.to_thread(
            apply_alignment_plan_to_project,
            proj,
            store.project_dir(proj) / "recordings" / uid(),
            src_path,
            plan,
            full_text,
            step_cb,
        )
        if token.event.is_set():
            bridge.remember_material_inputs(proj)
            bridge.preserve_task_candidate(proj)
            token.check()

        def apply(latest):
            check_input(latest)
            if original:
                for target, source, baseline in zip(latest.shots, proj.shots, original):
                    _copy_shot_result(target, source, baseline, AUDIO_RESULT_FIELDS)
            else:
                latest.shots = proj.shots
                for field in ("original_text", "working_text", "storyboard_text_hash", "storyboard_mode"):
                    setattr(latest, field, getattr(proj, field))

        update(f"已切分 {applied} 镜，正在写入音频和字幕", phase="write", work=(applied, len(plan), "镜"))
        try:
            latest = _save_scoped_result(project_id, apply)
        except (HTTPException, bridge.ProjectConflict):
            bridge.remember_material_inputs(proj)
            bridge.preserve_task_candidate(proj)
            raise
        update(f"已写入 {applied} 镜音频与精准字幕", stage=3, percent=100)
        return {"applied": applied, "project": _project_payload(latest)}

    rec = tasks.submit("whisper_align_apply", work, project_id=project_id, lane="audio", operation="alignment-apply", phase="cut", initial_message="正在准备逐镜切分…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


# ─────────────────────────────────────────────────────────────────────────────
# Settings, Profiles, Comment Templates, Prompts
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/settings")
def api_get_settings() -> dict[str, Any]:
    profiles = [sanitize_profile_for_client(p) for p in list_profiles(include_retired=False)]
    by_id = {p["id"]: p for p in profiles}
    intake = get_intake_config(store)
    active_llm = str(store.setting("active_llm", "") or "")
    active_image = str(store.setting("active_image", "") or "")
    active_tts = str(store.setting("active_tts", "") or "")
    if not active_llm:
        active_llm = next((p["id"] for p in profiles if "llm" in (p.get("kinds") or [])), "")
    if not active_image:
        active_image = next((p["id"] for p in profiles if "image" in (p.get("kinds") or [])), "")
    if not active_tts:
        active_tts = next((p["id"] for p in profiles if "audio" in (p.get("kinds") or [])), "")

    def _default_model_for(pid: str, saved_model: str) -> str:
        if saved_model:
            return saved_model
        prof = by_id.get(pid)
        if not prof:
            return ""
        if prof.get("model"):
            return str(prof["model"])
        enabled = prof.get("enabled_models") or []
        return str(enabled[0]) if enabled else ""

    llm_model = _default_model_for(active_llm, str(store.setting("llm_model", "") or ""))
    image_model = _default_model_for(active_image, str(store.setting("image_model", "") or ""))
    audio_model = _default_model_for(active_tts, str(store.setting("audio_model", "") or ""))
    draft_root = str(store.setting("draft_root", "") or (store.root / "drafts"))
    return {
        "active_llm": active_llm,
        "active_image": active_image,
        "active_tts": active_tts,
        "llm_provider_id": active_llm,
        "image_provider_id": active_image,
        "audio_provider_id": active_tts,
        "llm_model": llm_model,
        "image_model": image_model,
        "audio_model": audio_model,
        "draft_root": draft_root,
        "jianying_draft_root": draft_root,
        "whisper_url": str(store.setting("whisper_url", DEFAULT_WHISPER_URL) or DEFAULT_WHISPER_URL),
        "whisper_model": str(store.setting("whisper_model", DEFAULT_WHISPER_MODEL) or DEFAULT_WHISPER_MODEL),
        "profiles": profiles,
        "providers": profiles,
        "comment_templates": _load_all_comment_templates(),
        "jianying_presets": _load_jianying_presets(),
        "subtitle_fonts": [{"label": lbl, "value": val} for lbl, val in SUBTITLE_FONT_OPTIONS],
        "dynamics_animations": [{"value": k, "label": v} for k, v in ANIMATIONS.items()],
        "dynamics_motions": [{"value": k, "label": v} for k, v in KEYFRAME_MOTIONS.items()],
        "voice_options": _load_voice_options(),
        "llm_choices": list_llm_choices(),
        "intake_config": {
            "has_hhm_key": bool(intake.get("hhm_key")),
            "has_doubao_key": bool(intake.get("doubao_key")),
            "hhm_endpoint": intake.get("hhm_endpoint", ""),
            "doubao_resource": intake.get("doubao_resource", ""),
            "doubao_submit": intake.get("doubao_submit", ""),
            "doubao_query": intake.get("doubao_query", ""),
        },
        "henghengmao_base_url": intake.get("hhm_endpoint", ""),
        "doubao_asr_resource_id": intake.get("doubao_resource", ""),
    }


def _load_voice_options() -> list[dict[str, str]]:
    from app.hanghai_voices import HANGHAI_VOICES
    opts: list[dict[str, str]] = []
    seen: set[str] = set()
    for name, vid in HANGHAI_VOICES:
        if vid not in seen:
            opts.append({"label": f"{name}（原项目推荐）", "value": vid})
            seen.add(vid)
    for item in store.setting("cloned_voices", []) or []:
        if isinstance(item, dict) and item.get("voice_id") and item["voice_id"] not in seen:
            opts.append({"label": f"{item.get('name') or item['voice_id']}（克隆音色）", "value": str(item["voice_id"])})
            seen.add(str(item["voice_id"]))
    for label, vid in (
        ("青涩男声（MiniMax 默认）", "male-qn-qingse"),
        ("精英男声（MiniMax）", "male-qn-jingying"),
        ("成熟女声（MiniMax）", "female-yujie"),
        ("甜美女声（MiniMax）", "female-shaonv"),
        ("播音女声（豆包）", "zh_female_vv_uranus_bigtts"),
    ):
        if vid not in seen:
            opts.append({"label": label, "value": vid})
            seen.add(vid)
    return opts


@app.get("/api/settings/jianying-presets")
def api_get_jianying_presets() -> dict[str, Any]:
    return {
        "presets": _load_jianying_presets(),
        "subtitle_fonts": [{"label": lbl, "value": val} for lbl, val in SUBTITLE_FONT_OPTIONS],
        "dynamics_animations": [{"value": k, "label": v} for k, v in ANIMATIONS.items()],
        "dynamics_motions": [{"value": k, "label": v} for k, v in KEYFRAME_MOTIONS.items()],
    }


@app.put("/api/settings/jianying-presets")
def api_save_jianying_presets(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    presets = payload.get("presets")
    if not isinstance(presets, list):
        raise HTTPException(status_code=400, detail="presets 必须是数组")
    cleaned = [p for p in presets if isinstance(p, dict) and str(p.get("name") or "").strip()]
    for p in cleaned:
        if not p.get("id"):
            p["id"] = f"preset_{uid()[:8]}"
        if "dynamics_template" in p and p["dynamics_template"] is not None:
            try:
                p["dynamics_template"] = _sanitize_dynamics_template(p["dynamics_template"])
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.set_setting("jianying_presets", cleaned)
    return {"presets": _load_jianying_presets()}


@app.post("/api/settings/import-local-keys")
def api_import_local_keys() -> dict[str, Any]:
    bootstrap_local_intake_keys()
    hhm, doubao = _intake_keys()
    return {
        "imported": {"henghengmao": bool(hhm), "doubao": bool(doubao)},
        "settings": api_get_settings(),
    }


@app.put("/api/settings")
def api_put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    alias_map = {
        "llm_provider_id": "active_llm",
        "image_provider_id": "active_image",
        "audio_provider_id": "active_tts",
        "jianying_draft_root": "draft_root",
    }
    merged = dict(payload)
    for alias_k, canon_k in alias_map.items():
        found, val = _resolve_alias_value(payload, alias_k, canon_k, store.setting(canon_k, ""))
        if found:
            merged[canon_k] = val
    intake_in = dict(payload.get("intake_config") or {}) if isinstance(payload.get("intake_config"), dict) else {}
    for flat, nested in (("henghengmao_base_url", "hhm_endpoint"), ("doubao_asr_resource_id", "doubao_resource")):
        if flat in payload:
            intake_in[nested] = payload[flat]
    hhm_key = intake_in.get("hhm_key") or payload.get("henghengmao_api_key")
    doubao_key = intake_in.get("doubao_key") or payload.get("doubao_asr_token")
    current_intake = get_intake_config(store)
    for field, key, supplied in (("hhm_endpoint", "hhm_key", hhm_key),
                                  ("doubao_submit", "doubao_key", doubao_key),
                                  ("doubao_query", "doubao_key", doubao_key)):
        url = str(intake_in.get(field) or "").strip()
        if url and current_intake.get(key) and not supplied and _endpoint_origin(url) != _endpoint_origin(current_intake[field]):
            raise HTTPException(status_code=400, detail="修改服务域名时请重新填写该服务的密钥")
    for key in (
        "active_llm",
        "active_image",
        "active_tts",
        "llm_model",
        "image_model",
        "audio_model",
        "draft_root",
        "whisper_url",
        "whisper_model",
    ):
        if key in merged and merged[key] is not None:
            store.set_setting(key, str(merged[key]).strip())
    save_intake_config(
        store,
        hhm_key=hhm_key,
        hhm_endpoint=intake_in.get("hhm_endpoint"),
        doubao_key=doubao_key,
        doubao_resource=intake_in.get("doubao_resource"),
        doubao_submit=intake_in.get("doubao_submit"),
        doubao_query=intake_in.get("doubao_query"),
    )
    return api_get_settings()


def _endpoint_origin(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    return parsed.scheme.lower(), parsed.netloc.lower()


def _normalize_profile_kinds(raw_kinds: Any, fallback_kind: str = "llm") -> list[str]:
    if not isinstance(raw_kinds, list) or not raw_kinds:
        return ["tts" if fallback_kind == "audio" else fallback_kind]
    out: list[str] = []
    for k in raw_kinds:
        ks = str(k or "").strip()
        if not ks:
            continue
        canon = "tts" if ks == "audio" else ks
        if canon not in out:
            out.append(canon)
    return out or ["tts" if fallback_kind == "audio" else fallback_kind]


@app.post("/api/settings/profiles")
def api_create_profile(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    all_profiles = list_profiles(include_retired=True)
    new_id = str(payload.get("id") or f"custom-{uid()[:8]}").strip()
    if any(p.get("id") == new_id for p in all_profiles):
        raise HTTPException(status_code=400, detail="配置 ID 已存在")
    data = dict(payload)
    api_key = str(data.pop("api_key", "") or "").strip()
    kinds = _normalize_profile_kinds(data.get("kinds"), str(data.get("kind") or "llm"))
    primary_kind = str(data.get("kind") or (kinds[0] if kinds else "llm"))
    if primary_kind == "audio":
        primary_kind = "tts"
    enabled_models = data.get("enabled_models") if isinstance(data.get("enabled_models"), list) else []
    available_models = data.get("available_models") if isinstance(data.get("available_models"), list) else []
    default_model = str(data.get("model") or (enabled_models[0] if enabled_models else (available_models[0] if available_models else ""))).strip()
    profile = {
        "id": new_id,
        "kind": primary_kind,
        "kinds": kinds,
        "provider": str(data.get("provider") or "openai"),
        "name": str(data.get("name") or new_id).strip(),
        "base_url": str(data.get("base_url") or "").strip(),
        "model": default_model,
        "secret_ref": str(data.get("secret_ref") or new_id).strip(),
        "proxy_mode": str(data.get("proxy_mode") or "direct"),
    }
    for extra in ("models", "available_models", "enabled_models", "model_capabilities", "quality", "app_id", "reasoning_effort"):
        if extra in data:
            profile[extra] = data[extra]
    if api_key:
        Secrets.set(profile["secret_ref"], api_key)
    all_profiles.append(profile)
    store.set_setting("profiles", all_profiles)
    return {"profile": sanitize_profile_for_client(profile)}


@app.put("/api/settings/profiles/{pid}")
def api_update_profile(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    all_profiles = list_profiles(include_retired=True)
    target = next((p for p in all_profiles if p.get("id") == pid), None)
    if target is None:
        raise HTTPException(status_code=404, detail="API 配置不存在")
    data = dict(payload)
    api_key = str(data.pop("api_key", "") or "").strip()
    if "base_url" in data and _endpoint_origin(str(data["base_url"])) != _endpoint_origin(str(target.get("base_url") or "")):
        if not api_key and Secrets.get(target.get("secret_ref") or pid):
            raise HTTPException(status_code=400, detail="修改供应商域名时请重新填写密钥")
    if "kinds" in data and data["kinds"] is not None:
        norm_kinds = _normalize_profile_kinds(data["kinds"], str(target.get("kind") or "llm"))
        data["kinds"] = norm_kinds
        if "kind" not in data or not data.get("kind"):
            if str(target.get("kind") or "") not in norm_kinds:
                data["kind"] = norm_kinds[0]
    if "kind" in data and data["kind"] == "audio":
        data["kind"] = "tts"
    for key in (
        "name",
        "base_url",
        "model",
        "models",
        "kinds",
        "kind",
        "provider",
        "proxy_mode",
        "quality",
        "app_id",
        "available_models",
        "enabled_models",
        "model_capabilities",
        "reasoning_effort",
    ):
        if key in data and data[key] is not None:
            target[key] = data[key]
    enabled_models = target.get("enabled_models")
    if isinstance(enabled_models, list) and enabled_models:
        if not str(target.get("model") or "").strip() or str(target.get("model")) not in enabled_models:
            target["model"] = str(enabled_models[0]).strip()
    secret_ref = str(target.get("secret_ref") or pid)
    target["secret_ref"] = secret_ref
    if api_key:
        Secrets.set(secret_ref, api_key)
    store.set_setting("profiles", all_profiles)
    return {"profile": sanitize_profile_for_client(target)}


@app.delete("/api/settings/profiles/{pid}")
def api_delete_profile(pid: str) -> dict[str, Any]:
    all_profiles = list_profiles(include_retired=True)
    remaining = [p for p in all_profiles if p.get("id") != pid]
    if len(remaining) == len(all_profiles):
        raise HTTPException(status_code=404, detail="API 配置不存在")
    deleted = list(store.setting("deleted_profile_ids", []) or [])
    if pid not in deleted:
        deleted.append(pid)
    store.set_setting("deleted_profile_ids", deleted)
    store.set_setting("profiles", remaining)
    return {"ok": True}


@app.post("/api/settings/profiles/{pid}/fetch-models")
async def api_fetch_profile_models(pid: str) -> dict[str, Any]:
    try:
        profile = get_profile_by_id(pid)
        api = API(store, profile, bridge.CancelToken())
        models = await api.list_models()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    all_profiles = list_profiles(include_retired=True)
    for p in all_profiles:
        if p.get("id") == pid:
            p["available_models"] = models
    store.set_setting("profiles", all_profiles)
    return {"models": models}


@app.put("/api/settings/comment-templates")
def api_save_comment_templates(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    templates = payload.get("templates")
    if not isinstance(templates, list):
        raise HTTPException(status_code=400, detail="templates 必须是数组")
    cleaned = []
    for item in templates:
        if isinstance(item, dict) and str(item.get("name") or "").strip() and str(item.get("content") or "").strip():
            cleaned.append(
                {
                    "id": str(item.get("id") or uid()),
                    "name": str(item["name"]).strip(),
                    "content": str(item["content"]).strip(),
                }
            )
    store.set_setting("comment_guide_templates", cleaned)
    return {"comment_templates": _load_all_comment_templates()}


@app.post("/api/comment-guide/render")
def api_render_comment_guide(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    template_id = str(payload.get("template_id") or "").strip()
    template_text = str(payload.get("template_text") or "").strip()
    book_name = str(payload.get("book_name") or "").strip()
    title = str(payload.get("title") or "").strip()
    person_name = str(payload.get("person_name") or "").strip()
    templates = _load_all_comment_templates()
    tpl = next((t for t in templates if t["id"] == template_id), None)
    if tpl is not None:
        content = tpl["content"]
    elif template_text:
        content = template_text
    elif templates:
        content = templates[0]["content"]
    else:
        content = ""
    text = _render_comment_guide_enhanced(content, book_name=book_name, title=title, person_name=person_name)
    return {"text": text}


def _serialize_style_item(style: dict[str, Any], *, is_custom: bool = False) -> dict[str, Any]:
    prefix = str(style.get("prefix") or "").strip()
    suffix = str(style.get("suffix") or "").strip()
    neg = str(style.get("negativePrompt") or "").strip()
    parts: list[str] = []
    if prefix:
        parts.append(f"[前置画风词]\n{prefix}")
    if suffix:
        parts.append(f"[后置画质词]\n{suffix}")
    if neg:
        parts.append(f"[负向排除词]\n{neg}")
    content = str(style.get("content") or "\n\n".join(parts))
    return {
        **style,
        "id": str(style.get("id") or ""),
        "name": str(style.get("name") or style.get("id") or ""),
        "title": str(style.get("name") or style.get("id") or ""),
        "kind": "style",
        "category": "style",
        "is_custom": is_custom,
        "content": content,
    }


STUDIO_TRACKS: tuple[dict[str, Any], ...] = (
    {"value": "general", "label": "通用口播", "rewrite_id": "12", "image_id": "11"},
    {"value": "person", "label": "人物故事", "rewrite_id": "9", "image_id": "8"},
    {"value": "culture", "label": "传统文化（国学）", "rewrite_id": "16", "image_id": "15"},
    {"value": "health", "label": "健康图书（科普）", "rewrite_id": "6", "image_id": "5"},
    {"value": "commerce", "label": "电商带货（商品）", "rewrite_id": "19", "image_id": "18"},
    {"value": "folk", "label": "民间故事", "rewrite_id": "22", "image_id": "21"},
    {"value": "inspiration", "label": "心灵鸡汤（励志）", "rewrite_id": "25", "image_id": "24"},
    {"value": "picturebook", "label": "绘本故事", "rewrite_id": "28", "image_id": "27"},
    {"value": "emotion_books", "label": "情绪管理图书", "rewrite_id": "38", "image_id": "24"},
)


def _classify_prompt_metadata(pid: str, title: str) -> dict[str, Any]:
    sid = str(pid)
    rewrite_tracks = [t for t in STUDIO_TRACKS if t["rewrite_id"] == sid]
    image_tracks = [t for t in STUDIO_TRACKS if t["image_id"] == sid]
    if rewrite_tracks:
        return {
            "prompt_group": "copy_rewrite",
            "prompt_group_label": "文案改写",
            "track_keys": [t["value"] for t in rewrite_tracks],
            "track_labels": [t["label"] for t in rewrite_tracks],
        }
    if image_tracks:
        return {
            "prompt_group": "storyboard_image",
            "prompt_group_label": "分镜生图",
            "track_keys": [t["value"] for t in image_tracks],
            "track_labels": [t["label"] for t in image_tracks],
        }
    if sid == "13" or "分句" in title or "拆分" in title:
        return {
            "prompt_group": "storyboard_split",
            "prompt_group_label": "分镜拆句",
            "track_keys": [],
            "track_labels": ["全赛道通用"],
        }
    if sid == "37" or "预审" in title or "检查" in title:
        return {
            "prompt_group": "copy_review",
            "prompt_group_label": "文案预审",
            "track_keys": [],
            "track_labels": ["全赛道通用"],
        }
    if "封面" in title:
        return {
            "prompt_group": "cover_image",
            "prompt_group_label": "封面生图",
            "track_keys": [],
            "track_labels": ["全赛道通用"],
        }
    return {
        "prompt_group": "other",
        "prompt_group_label": "其他提示词",
        "track_keys": [],
        "track_labels": [],
    }


@app.get("/api/prompts")
def api_get_prompts() -> dict[str, Any]:
    prompts.sync_overrides()
    custom_styles = [s for s in (store.setting("custom_styles", []) or []) if isinstance(s, dict)]
    custom_by_id = {str(s.get("id") or ""): s for s in custom_styles if s.get("id")}
    prompt_list: list[dict[str, Any]] = []
    for pid, item in prompts.data.items():
        if not isinstance(item, dict):
            continue
        raw_text = str(item.get("raw_text") or "")
        title = str(item.get("name") or item.get("title") or f"提示词 #{pid}")
        meta = _classify_prompt_metadata(str(pid), title)
        desc_parts = []
        if item.get("source_label"):
            desc_parts.append(str(item["source_label"]))
        if item.get("runtime_variables"):
            desc_parts.append("变量: " + ", ".join(str(v) for v in item["runtime_variables"]))
        prompt_list.append(
            {
                **item,
                **meta,
                "id": str(pid),
                "name": title,
                "title": title,
                "kind": "prompt",
                "category": "prompt",
                "description": " · ".join(desc_parts),
                "content": raw_text,
                "raw_text": raw_text,
            }
        )

    merged_styles: list[dict[str, Any]] = []
    seen_style_ids: set[str] = set()
    for s in prompts.styles:
        sid = str(s.get("id") or "")
        if sid in custom_by_id:
            merged_styles.append(_serialize_style_item({**s, **custom_by_id[sid]}, is_custom=True))
        else:
            merged_styles.append(_serialize_style_item(s, is_custom=False))
        seen_style_ids.add(sid)
    for s in custom_styles:
        sid = str(s.get("id") or "")
        if sid and sid not in seen_style_ids:
            merged_styles.append(_serialize_style_item(s, is_custom=True))
            seen_style_ids.add(sid)

    return {
        "prompts": prompt_list,
        "styles": merged_styles,
        "tracks": list(STUDIO_TRACKS),
    }


@app.put("/api/prompts/{pid}")
def api_update_prompt(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    builtin_style_ids = {str(s.get("id") or "") for s in prompts.styles}
    is_style = payload.get("kind") == "style" or payload.get("category") == "style" or str(pid) in builtin_style_ids
    if is_style:
        custom_styles = [s for s in (store.setting("custom_styles", []) or []) if isinstance(s, dict)]
        base_style = next((copy.deepcopy(s) for s in prompts.styles if str(s.get("id") or "") == str(pid)), {"id": str(pid)})
        existing = next((s for s in custom_styles if str(s.get("id") or "") == str(pid)), None)
        merged = {**base_style, **(existing or {})}
        for field in ("name", "description", "tag", "shortName", "prefix", "suffix", "negativePrompt"):
            if field in payload and payload[field] is not None:
                merged[field] = str(payload[field])
        if "content" in payload and not any(k in payload for k in ("prefix", "suffix", "negativePrompt")):
            merged["prefix"] = str(payload["content"])
        if existing is not None:
            existing.update(merged)
        else:
            custom_styles.append(merged)
        _save_prompt_version("style", pid, merged, "custom_styles", custom_styles)
        return {"style": _serialize_style_item(merged, is_custom=True)}

    overrides = store.setting("prompt_overrides", {}) or {}
    if not isinstance(overrides, dict):
        overrides = {}
    entry = dict(overrides.get(str(pid), {}))
    if "raw_text" in payload:
        entry["raw_text"] = str(payload["raw_text"])
    elif "content" in payload:
        entry["raw_text"] = str(payload["content"])
    elif "prompt" in payload:
        entry["raw_text"] = str(payload["prompt"])
    if "name" in payload:
        entry["name"] = str(payload["name"])
    overrides[str(pid)] = entry
    item = {**prompts.builtin_data.get(str(pid), {}), **entry}
    _save_prompt_version("prompt", pid, item, "prompt_overrides", overrides)
    prompts.sync_overrides()
    return {"prompt": prompts.data.get(str(pid), entry)}


def _save_prompt_version(kind, item_id, item, settings_key, settings_value):
    history_key = f"studio_versions:{kind}:{item_id}"
    with store.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT value FROM settings WHERE key=?", (history_key,)).fetchone()
        history = json.loads(row["value"]) if row else []
        history.append({"id": uid(), "version": digest(item), "created": now(), "data": item})
        connection.executemany("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                               [(settings_key, json.dumps(settings_value, ensure_ascii=False)),
                                (history_key, json.dumps(history, ensure_ascii=False))])


@app.get("/api/prompts/{pid}/versions")
def api_prompt_versions(pid: str, kind: str = Query("prompt")):
    if kind not in {"prompt", "style"}:
        raise HTTPException(status_code=400, detail="未知版本类型")
    return {"versions": list(reversed(store.setting(f"studio_versions:{kind}:{pid}", [])))}


# ─────────────────────────────────────────────────────────────────────────────
# Standalone Lab Endpoints (Image / TTS)
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/lab/image")
async def api_lab_image(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    prompt_text = str(payload.get("prompt") or "").strip()
    if not prompt_text:
        raise HTTPException(status_code=400, detail="请先输入绘图提示词")
    ratio = str(payload.get("ratio") or "9:16").strip()
    resolution = str(payload.get("resolution") or "2K").strip()
    style_id = str(payload.get("style_id") or "none").strip()

    async def work(token, update):
        cfg = bridge.resolve_model("image", str(payload.get("model") or ""))
        style = prompts.style(style_id, store.setting("custom_styles", []))
        composed = prompts.compose(prompt_text, style)
        neg = style.get("negativePrompt", "")
        update("正在实验室生图…", stage=0, percent=30)
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        info = await api.image(
            composed,
            neg,
            ratio,
            resolution,
            store.root / "lab" / "images",
            "lab/image/" + uid()[:8],
            force=True,
        )
        store.lab_add("image", info["path"], {**info, "source": {
            "prompt": prompt_text, "ratio": ratio, "resolution": resolution, "style": style_id, "model": cfg["model"],
        }})
        update("实验室生图完成", stage=1, percent=100)
        return info

    rec = tasks.submit("lab_image", work, initial_message="正在生成测试图片…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/lab/tts")
async def api_lab_tts(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先输入配音文案")
    voice_id = str(payload.get("voice_id") or "male-qn-qingse").strip()
    speed = float(payload.get("speed") or 1.0)

    async def work(token, update):
        cfg = bridge.resolve_model("tts", str(payload.get("model") or ""))
        update("正在等待配音模型返回音频", stage=0, percent=30, phase="tts_render")
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        info = await api.synthesize(
            text,
            voice_id,
            speed,
            store.root / "lab" / "audio",
            "lab/tts/" + uid()[:8],
            force=True,
        )
        update("正在写入配音结果", phase="write")
        store.lab_add("tts", info["path"], {**info, "source": {
            "text": text, "voice": voice_id, "speed": speed, "model": cfg["model"],
        }})
        update("实验室配音完成", stage=1, percent=100)
        return info

    rec = tasks.submit("lab_tts", work, phase="prepare", initial_message="正在合成测试配音…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.get("/api/lab/history/{kind}")
def api_lab_history(kind: str):
    if kind not in {"image", "tts", "subtitle"}:
        raise HTTPException(status_code=404, detail="未知工具")
    items = []
    for entry in store.lab_list(kind)[:40]:
        try:
            info = json.loads(entry["data"])
            if not isinstance(info, dict):
                continue
            path = _managed_file(entry["path"], "lab", "uploads")
            items.append({"id": entry["id"], "created": entry["created"], "available": bool(path),
                          "url": _media_url_for(str(path)) if path else "", "source": info.get("source", {}),
                          "cues": info.get("cues", []) if kind == "subtitle" else []})
        except (TypeError, ValueError):
            continue
    return {"items": items}


# ─────────────────────────────────────────────────────────────────────────────
# Tasks & Records
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/tasks")
def api_list_tasks(active_project_id: str = "") -> dict[str, Any]:
    if active_project_id:
        return {"tasks": tasks.active_for_project(active_project_id)}
    return {"tasks": tasks.list_all(limit=50)}


@app.get("/api/tasks/{tid}")
def api_get_task(tid: str) -> dict[str, Any]:
    rec = tasks.get(tid)
    if not rec:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {**rec, "task": rec}


@app.post("/api/tasks/{tid}/cancel")
async def api_cancel_task(tid: str) -> dict[str, Any]:
    rec = tasks.cancel(tid)
    if not rec:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {**rec, "task": rec}


def _task_media_candidates(project: Project, tid: str):
    task = tasks.get(tid)
    if not task or task.get("project_id") != project.id or not task.get("unadopted"):
        return []
    try:
        data = json.loads((store.root / "studio-candidates" / f"{tid}.json").read_text(encoding="utf-8"))
        candidate = Project.from_dict(data["candidate"])
        before = {item["id"]: item for item in data.get("before", {}).get("shots", [])}
    except (OSError, ValueError, TypeError, KeyError):
        return []
    if candidate.id != project.id:
        return []
    folder = store.project_dir(project).resolve()
    current = {shot.id: shot for shot in project.shots}
    items = []
    for shot in candidate.shots:
        current_shot = current.get(shot.id)
        if not current_shot:
            continue
        for kind in ("image", "audio"):
            file = getattr(shot, kind)
            if not file or file == getattr(current_shot, kind) or file == before.get(shot.id, {}).get(kind):
                continue
            if any(isinstance(entry, dict) and entry.get("path") == file for entry in getattr(current_shot, f"{kind}_history")):
                continue
            path = _managed_file(file, "projects")
            if path and path.is_relative_to(folder):
                items.append((shot, kind, file))
    return items


def _task_cover_candidate(project: Project, tid: str):
    task = tasks.get(tid)
    if not task or task.get("type") != "cover_generate" or task.get("project_id") != project.id or not task.get("unadopted"):
        return None
    try:
        data = json.loads((store.root / "studio-candidates" / f"{tid}.json").read_text(encoding="utf-8"))
        candidate = data["settings"]["studio_cover"]
        cover = next((entry for entry in candidate["history"] if entry["id"] == candidate["active"]), None)
        if not cover or any(entry["id"] == cover["id"] for entry in _cover_state(project)["history"]):
            return None
        path = _managed_file(cover["path"], "projects")
        if path and path.is_relative_to(store.project_dir(project).resolve() / "cover"):
            return cover
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return None


@app.get("/api/projects/{pid}/unadopted-media")
def api_unadopted_media(pid: str):
    project = _load_project_or_404(pid)
    entries = []
    for task in tasks.list_all(limit=100, project_id=pid):
        if cover := _task_cover_candidate(project, task["id"]):
            entries.append({"task_id": task["id"], "shot_id": "", "kind": "cover", "path": cover["path"],
                            "url": _media_url_for(cover["path"]), "text": cover.get("config", {}).get("main_title", "封面")})
        for shot, kind, path in _task_media_candidates(project, task["id"]):
            entries.append({"task_id": task["id"], "shot_id": shot.id, "kind": kind,
                            "path": path, "url": _media_url_for(path), "text": shot.text})
    return {"items": entries}


def _apply_media_candidate(project, item):
    task_id = str(item.get("task_id") or "")
    if item.get("kind") == "cover":
        cover = _task_cover_candidate(project, task_id)
        if not cover or cover["path"] != item.get("path"):
            raise HTTPException(status_code=404, detail="找不到可采用的封面")
        state = _cover_state(project)
        state["history"].append(cover)
        state["active"] = cover["id"]
        project._pending_studio_settings = {"studio_cover": state}
        return

    for source, kind, path in _task_media_candidates(project, task_id):
        if (source.id, kind, path) != (item.get("shot_id"), item.get("kind"), item.get("path")):
            continue
        target = next(shot for shot in project.shots if shot.id == source.id)
        fields = ("image", "image_hash", "style_snapshot") if kind == "image" else ("audio", "audio_hash", "duration_us", "subtitles")
        for field in fields:
            setattr(target, field, copy.deepcopy(getattr(source, field)))
        previous = getattr(target, f"{kind}_history")
        adopted = [copy.deepcopy(entry) for entry in getattr(source, f"{kind}_history") if entry.get("path") == path]
        previous.extend(entry for entry in adopted if entry not in previous)
        return
    raise HTTPException(status_code=404, detail="找不到此镜头可采用的素材")


@app.post("/api/projects/{pid}/unadopted-media")
def api_adopt_media(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    items = payload.get("items", [payload])
    if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
        raise HTTPException(status_code=400, detail="请先选择待采纳素材")
    slots = set()
    for item in items:
        kind, shot_id = item.get("kind"), item.get("shot_id")
        if kind not in ("cover", "image", "audio") or (kind != "cover" and not isinstance(shot_id, str)):
            raise HTTPException(status_code=400, detail="素材类型或镜头无效")
        slot = (kind, "" if kind == "cover" else shot_id)
        if slot in slots:
            raise HTTPException(status_code=400, detail="同一镜头的同类素材只能采用一份")
        slots.add(slot)
        _apply_media_candidate(project, item)
    store.save(project)
    return {"project": _project_payload(project), "adopted": len(items)}


@app.get("/api/records")
def api_get_records(days: int = Query(3, ge=1, le=30)) -> dict[str, Any]:
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with store.connect() as c:
        rows = [
            dict(r)
            for r in c.execute(
                "SELECT * FROM attempts WHERE created >= ? ORDER BY created DESC LIMIT 100",
                (cutoff,),
            ).fetchall()
        ]
    parsed_rows = []
    for r in rows:
        try:
            data = json.loads(r.get("data") or "{}")
            if not isinstance(data, dict):
                data = {}
        except Exception:
            data = {}
        inputs = data.get("inputs") if isinstance(data.get("inputs"), dict) else {}
        result = data.get("result") if isinstance(data.get("result"), dict) else {}
        usage = data.get("usage") or result.get("usage") or {}
        cost = usage.get("cost_usd") if isinstance(usage, dict) else None
        try:
            elapsed_ms = round(max(0, (datetime.fromisoformat(r["updated"]) - datetime.fromisoformat(r["created"])).total_seconds()) * 1000)
        except (TypeError, ValueError):
            elapsed_ms = None
        cache_hit = data.get("cache_hit", result.get("cache_hit"))
        parsed_rows.append(
            {
                "id": r["id"],
                "kind": r["kind"],
                "scope": r["scope"],
                "status": r["status"],
                "provider": r["provider"],
                "model": str(inputs.get("model") or r["provider"] or ""),
                "prompt_summary": str(inputs.get("prompt") or inputs.get("user") or inputs.get("text") or "")[:200],
                "result_path": str(result.get("path") or ""),
                "error": str(data.get("error") or ""),
                "elapsed_ms": elapsed_ms,
                "cache_hit": cache_hit if isinstance(cache_hit, bool) else False,
                "cost": cost if type(cost) in (float, int) and math.isfinite(cost) else None,
                "currency": "USD" if type(cost) in (float, int) and math.isfinite(cost) else "",
                "created": r["created"],
                "updated": r["updated"],
            }
        )
    for task in tasks.list_all(limit=100):
        for index, hit in enumerate(task.get("cache_hits", [])):
            if hit["created"] >= cutoff:
                parsed_rows.append({**hit, "id": f"{task['id']}-cache-{index}", "status": "succeeded",
                                    "cache_hit": True, "cost": 0, "currency": "", "scope": task.get("project_id")})
    return {"records": sorted(parsed_rows, key=lambda row: row["created"], reverse=True)[:100]}


# ─────────────────────────────────────────────────────────────────────────────
# Frontend Compatibility & Aliased Routes
# ─────────────────────────────────────────────────────────────────────────────


async def _fetch_models_direct(base_url: str, api_key: str = "") -> list[str]:
    base = str(base_url or "").strip().rstrip("/")
    if not base:
        raise HTTPException(status_code=400, detail="请先填写供应商 Base URL")
    url = f"{base}/models"
    headers = {"Accept": "application/json"}
    if api_key and str(api_key).strip():
        headers["Authorization"] = f"Bearer {str(api_key).strip()}"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=15.0)) as client:
            resp = await client.get(url, headers=headers)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"拉取模型列表失败：{exc}") from exc
    if resp.status_code >= 400:
        raise HTTPException(
            status_code=400,
            detail=f"拉取模型列表失败（HTTP {resp.status_code}）：{resp.text[:200]}",
        )
    try:
        data = resp.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="接口返回的模型列表不是有效 JSON") from exc
    rows = data.get("data", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    model_ids: list[str] = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip():
            model_ids.append(row["id"].strip())
        elif isinstance(row, str) and row.strip():
            model_ids.append(row.strip())
    return sorted(dict.fromkeys(model_ids))


@app.get("/api/providers")
def api_list_providers() -> dict[str, Any]:
    profiles = [sanitize_profile_for_client(p) for p in list_profiles(include_retired=False)]
    return {"providers": profiles}


@app.post("/api/providers")
def api_create_provider(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return api_create_profile(payload)


@app.post("/api/providers/fetch-models")
async def api_fetch_provider_models_unsaved(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    base_url = str(payload.get("base_url") or "").strip()
    api_key = str(payload.get("api_key") or "").strip()
    models = await _fetch_models_direct(base_url, api_key)
    return {"models": models}


@app.put("/api/providers/{pid}")
def api_update_provider(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return api_update_profile(pid, payload)


@app.delete("/api/providers/{pid}")
def api_delete_provider(pid: str) -> dict[str, Any]:
    return api_delete_profile(pid)


@app.post("/api/providers/{pid}/fetch-models")
async def api_fetch_provider_models_by_id(
    pid: str, payload: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    base_url = str(payload.get("base_url") or "").strip()
    api_key = str(payload.get("api_key") or "").strip()
    if base_url:
        if not api_key:
            try:
                existing = get_profile_by_id(pid)
                secret_ref = str(existing.get("secret_ref") or pid)
                if _endpoint_origin(base_url) == _endpoint_origin(str(existing.get("base_url") or "")):
                    api_key = str(Secrets.get(secret_ref) or "")
            except ValueError:
                pass
        models = await _fetch_models_direct(base_url, api_key)
        return {"models": models}
    return await api_fetch_profile_models(pid)


# ── Comment Guide Templates CRUD ─────────────────────────────────────────────


@app.get("/api/comment-guide/templates")
def api_list_comment_templates() -> dict[str, Any]:
    return {"templates": _load_all_comment_templates()}


@app.post("/api/comment-guide/templates")
def api_create_comment_template(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    content = str(payload.get("content") or "").strip()
    if not name or not content:
        raise HTTPException(status_code=400, detail="请填写模板名称和文案内容")
    templates = _load_all_comment_templates()
    new_tpl = {
        "id": str(payload.get("id") or uid()).strip(),
        "name": name,
        "content": content,
    }
    if any(t.get("id") == new_tpl["id"] for t in templates):
        raise HTTPException(status_code=409, detail="模板 ID 已存在")
    templates.append(new_tpl)
    store.set_setting("comment_guide_templates", templates)
    return {"template": new_tpl, "templates": _load_all_comment_templates()}


@app.put("/api/comment-guide/templates/{tid}")
def api_update_comment_template(tid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    templates = _load_all_comment_templates()
    target = next((t for t in templates if t.get("id") == tid), None)
    if target is None:
        raise HTTPException(status_code=404, detail="评论区引导模板不存在")
    if "name" in payload and str(payload["name"]).strip():
        target["name"] = str(payload["name"]).strip()
    if "content" in payload and str(payload["content"]).strip():
        target["content"] = str(payload["content"]).strip()
    store.set_setting("comment_guide_templates", templates)
    return {"template": target, "templates": _load_all_comment_templates()}


@app.delete("/api/comment-guide/templates/{tid}")
def api_delete_comment_template(tid: str) -> dict[str, Any]:
    templates = _load_all_comment_templates()
    remaining = [t for t in templates if t.get("id") != tid]
    if len(remaining) == len(templates):
        raise HTTPException(status_code=404, detail="评论区引导模板不存在")
    store.set_setting("comment_guide_templates", remaining)
    return {"ok": True, "templates": _load_all_comment_templates()}


# ── Project Copy / Shots / Audio / Cover / Export Aliases ────────────────────


@app.post("/api/projects/{pid}/copy/check")
async def api_project_copy_check(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_rewrite(pid, {**payload, "role": "review"})


@app.post("/api/projects/{pid}/copy/rewrite")
async def api_project_copy_rewrite(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_rewrite(pid, {**payload, "role": "rewrite"})


@app.post("/api/projects/{pid}/shots/split")
async def api_project_shots_split(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_split(pid, payload)


@app.post("/api/projects/{pid}/shots/prompts")
async def api_project_shots_prompts(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_prompts(pid, payload)


@app.post("/api/projects/{pid}/shots/first-image")
async def api_project_shots_first_image(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_images(pid, {**payload, "shot_index": 0})


@app.post("/api/projects/{pid}/shots/batch-images")
async def api_project_shots_batch_images(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_images(pid, {**payload, "concurrency": payload.get("concurrency", 2)})


@app.put("/api/projects/{pid}/shots/{shot_ref}")
def api_update_single_shot(pid: str, shot_ref: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    existing = p.shots[shot_idx]
    normalized = _normalize_shot_dict(payload, existing)
    for k, v in normalized.items():
        if k != "id":
            setattr(existing, k, v)
    p.touch()
    store.save(p)
    return {"project": _project_payload(p)}


@app.post("/api/projects/{pid}/shots/{shot_ref}/prompt")
async def api_single_shot_prompt(
    pid: str, shot_ref: str, payload: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    narration = payload.get("narration") if payload.get("narration") is not None else payload.get("text")
    return await api_project_prompts(pid, {"shot_ref": p.shots[shot_idx].id, "narration": narration})


@app.post("/api/projects/{pid}/shots/{shot_ref}/image")
async def api_single_shot_image(
    pid: str, shot_ref: str, payload: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    img_prompt = payload.get("image_prompt") if payload.get("image_prompt") is not None else payload.get("prompt")
    return await api_project_images(pid, {"shot_ref": p.shots[shot_idx].id, "image_prompt": img_prompt})


@app.post("/api/projects/{pid}/shots/{shot_ref}/audio")
async def api_single_shot_audio(
    pid: str, shot_ref: str, payload: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    return await api_project_tts(pid, {"shot_ref": p.shots[shot_idx].id})


@app.post("/api/projects/{pid}/shots/{shot_ref}/select-image")
def api_select_shot_image(pid: str, shot_ref: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    path = str(payload.get("image_path") or payload.get("path") or "").strip()
    if not path:
        raise HTTPException(status_code=400, detail="请指定要切换的图片路径")
    shot = p.shots[shot_idx]
    in_history = any(isinstance(h, dict) and h.get("path") == path for h in (shot.image_history or []))
    if not in_history or not _managed_file(path, "projects"):
        raise HTTPException(status_code=404, detail="历史图片文件不存在")
    return api_restore_shot_history(pid, shot_ref, {"kind": "image", "path": path})


@app.post("/api/projects/{pid}/audio/batch")
async def api_project_audio_batch(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_tts(pid, payload)


@app.post("/api/projects/{pid}/audio/align-upload")
async def api_project_audio_align_upload(
    pid: str,
    file: UploadFile = File(...),
    calibration_mode: str = Form(""),
    calibrate_mode: str = Form(""),
    cal_mode: str = Form(""),
    llm_model: str = Form(""),
    llm_profile_id: str = Form(""),
    model: str = Form(""),
    language: str = Form("zh"),
    max_chars: int = Form(9),
    single_line: bool = Form(True),
    strip_punct: bool = Form(True),
    max_shots: int = Form(20),
) -> dict[str, Any]:
    _load_project_or_404(pid)
    effective_cal = (calibration_mode or calibrate_mode or cal_mode or "local").strip()
    eff_profile_id = llm_profile_id.strip()
    eff_llm_model = llm_model.strip()
    if "::" in eff_llm_model and not eff_profile_id:
        eff_profile_id, eff_llm_model = eff_llm_model.split("::", 1)

    uploads_dir = store.root / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    orig_name = Path(file.filename or "audio.mp3").name
    saved_path = uploads_dir / f"{uid()[:10]}_{orig_name}"
    saved_path.write_bytes(await file.read())
    whisper_url = str(store.setting("whisper_url", DEFAULT_WHISPER_URL) or DEFAULT_WHISPER_URL)
    whisper_model = str(model or store.setting("whisper_model", DEFAULT_WHISPER_MODEL) or DEFAULT_WHISPER_MODEL)

    async def work(token, update):
        proj = store.load(pid)

        def step_cb(stage: int, pct: int, msg: str) -> None:
            phase = ("prepare_audio", "recognize", "audio_process", "calibrate")[min(stage, 3)]
            update(msg.replace("RTX 3060", "本地服务"), stage=stage, percent=min(90, pct), phase=phase)

        asr_result = await transcribe_local_whisper_chunked(
            saved_path,
            base_url=whisper_url,
            model=whisper_model,
            language=language or "zh",
            token=token,
            step_cb=step_cb,
        )
        token.check()
        source_duration = await asyncio.to_thread(audio_duration, saved_path)
        if source_duration <= 0:
            raise ValueError("无法读取原始录音时长")
        # Resampling for recognition can round the end past the original file by a few samples.
        asr_result = {**asr_result, "duration_us": source_duration}
        cues = build_ruled_cues(
            asr_result,
            max_chars=max(4, min(24, int(max_chars))),
            single_line=bool(single_line),
            strip_punct=bool(strip_punct),
        )
        effective_ref = (proj.working_text or proj.original_text or "").strip()
        if effective_cal == "local" and effective_ref:
            update("正在按原稿校准字幕", phase="calibrate")
            cues, _ = await asyncio.to_thread(
                calibrate_cues_local,
                cues,
                effective_ref,
                strip_punct=bool(strip_punct),
                step_cb=step_cb,
            )
        elif effective_cal == "llm":
            update("正在等待模型校准字幕", phase="calibrate")
            llm_cfg = get_profile_by_id(eff_profile_id, "llm") if eff_profile_id else get_profile("llm")
            if eff_llm_model:
                llm_cfg["model"] = eff_llm_model
            cues, _ = await calibrate_cues_llm(
                store,
                llm_cfg,
                cues,
                effective_ref,
                strip_punct=bool(strip_punct),
                token=token,
                step_cb=step_cb,
            )

        cues = [{**cue, "end_us": min(cue["end_us"], source_duration)}
                for cue in cues if cue["start_us"] < min(cue["end_us"], source_duration)]
        token.check()
        update("正在计算分镜时间轴对齐方案…", stage=4, percent=94, phase="match")
        create_new = not bool(proj.shots)
        if create_new:
            plan = build_shots_from_cues(asr_result, cues, max_shots=int(max_shots or 20))
        else:
            plan = plan_shot_alignment(asr_result, cues, proj.shots)
        if not plan or any(not 0 <= row["start_us"] < row["end_us"] <= source_duration for row in plan):
            raise ValueError("录音时长与分镜数量不匹配，无法生成有效的切分区间")
        enriched_plan = _enrich_alignment_plan(plan)

        update(f"已匹配 {len(enriched_plan)} 镜，等待确认", stage=4, percent=100, phase="confirm")
        return {
            "src_path": str(saved_path),
            "session_id": str(saved_path),
            "audio_path": str(saved_path),
            "plan": enriched_plan,
            "alignments": enriched_plan,
            "cues": cues,
            "text": asr_result.get("text", ""),
            "duration_us": int(asr_result.get("duration_us") or 0),
            "create_new": create_new,
            "project_updated": proj.updated,
            "alignment_input": _alignment_input(proj),
        }

    rec = tasks.submit("audio_align_upload", work, project_id=pid, lane="audio", phase="prepare_audio",
                       initial_message="录音已上传，准备处理音轨…")
    return {"task_id": rec["id"], "status": rec["status"], "task": rec}


@app.post("/api/projects/{pid}/audio/apply-alignment")
async def api_project_audio_apply_alignment(
    pid: str, payload: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    raw_plan = payload.get("plan") if payload.get("plan") is not None else (payload.get("alignments") or [])
    if not isinstance(raw_plan, list):
        raise HTTPException(status_code=400, detail="请提交有效的对齐计划")
    preview_input = None
    if task_id := payload.get("preview_task_id"):
        task = tasks.get(str(task_id))
        preview = (task.get("result") or {}) if task and task.get("type") == "audio_align_upload" and task.get("project_id") == pid else {}
        if (not preview or preview.get("src_path") != (payload.get("src_path") or payload.get("session_id"))
                or preview.get("project_updated") != payload.get("project_updated") or len(preview["alignments"]) != len(raw_plan)):
            raise HTTPException(status_code=409, detail="对齐方案已失效，请重新识别")
        preview_input = preview.get("alignment_input")
        for row, original in zip(raw_plan, preview["alignments"]):
            if not isinstance(row, dict) or row.get("index") != original["index"]:
                raise HTTPException(status_code=400, detail="对齐镜头顺序已变更，请重新识别")
            if original.get("needs_confirmation") and row.get("confirmed") is not True:
                raise HTTPException(status_code=400, detail=f"请先试听和确认第 {original['index'] + 1} 镜")
    norm_plan: list[dict[str, Any]] = []
    previous_end = 0
    for i, row in enumerate(raw_plan or []):
        if not isinstance(row, dict):
            continue
        item = dict(row)
        try:
            old_start = int(item.get("start_us") or 0)
            old_end = int(item.get("end_us") or 0)
            for key, original in (("start", old_start), ("end", old_end)):
                requested = item.get(key)
                item[key + "_us"] = (
                    int(round(float(requested) * 1e6))
                    if requested is not None and float(requested) != round(original / 1e6, 2)
                    else original
                )
        except (TypeError, ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail=f"第 {i+1} 镜时间无效") from exc
        start_us, end_us = item["start_us"], item["end_us"]
        if start_us < previous_end or end_us <= start_us:
            raise HTTPException(status_code=400, detail=f"第 {i+1} 镜音频区间无效或重叠")
        previous_end = end_us
        item["duration_us"] = end_us - start_us
        original_text = item.get("matched_text") or item.get("shot_text") or ""
        edited_text = str(item.get("subtitle_text") or "").strip()
        if edited_text and edited_text != original_text:
            item["cues"] = [{"start_us": 0, "end_us": item["duration_us"], "text": edited_text, "provenance": "manual"}]
        elif start_us != old_start:
            for cue in item.get("cues") or []:
                cue["start_us"] += old_start - start_us
                cue["end_us"] += old_start - start_us
        if "index" not in item:
            item["index"] = i
        norm_plan.append(item)
    mapped = {
        "project_id": pid,
        "src_path": str(payload.get("src_path") or payload.get("session_id") or payload.get("audio_path") or "").strip(),
        "plan": norm_plan,
        "full_text": str(payload.get("full_text") or "").strip(),
        "project_updated": payload.get("project_updated"),
    }
    return await _submit_alignment(mapped, preview_input)


@app.post("/api/projects/{pid}/cover/suggest")
async def api_project_cover_suggest(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_cover_extract(pid, payload)


@app.post("/api/projects/{pid}/export/jianying")
async def api_project_export_jianying(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_export(pid, payload)


# ── Standalone Tools Aliases ─────────────────────────────────────────────────


@app.post("/api/tools/image/generate")
async def api_tools_image_generate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    mapped = dict(payload)
    if "aspect_ratio" in payload and "ratio" not in payload:
        mapped["ratio"] = payload["aspect_ratio"]
    if "style" in payload and "style_id" not in payload:
        mapped["style_id"] = payload["style"]
    return await api_lab_image(mapped)


@app.post("/api/tools/audio/generate")
async def api_tools_audio_generate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    mapped = dict(payload)
    if "voice" in payload and "voice_id" not in payload:
        mapped["voice_id"] = payload["voice"]
    return await api_lab_tts(mapped)


@app.post("/api/tools/subtitle/transcribe")
async def api_tools_subtitle_transcribe(
    file: UploadFile = File(...),
    model: str = Form(""),
    language: str = Form("zh"),
    max_chars: int = Form(9),
    single_line: bool = Form(True),
    strip_punct: bool | None = Form(None),
    remove_punctuation: bool | None = Form(None),
    cal_mode: str = Form(""),
    calibration_mode: str = Form(""),
    calibrate_mode: str = Form(""),
    ref_text: str = Form(""),
    reference_text: str = Form(""),
    llm_profile_id: str = Form(""),
    llm_model: str = Form(""),
    project_id: str = Form(""),
    merge_short_sec: float = Form(0),
) -> dict[str, Any]:
    eff_strip = strip_punct if strip_punct is not None else (remove_punctuation if remove_punctuation is not None else True)
    eff_cal = (calibration_mode or calibrate_mode or cal_mode or "none").strip()
    eff_ref = (reference_text or ref_text or "").strip()
    eff_profile_id = llm_profile_id.strip()
    eff_llm_model = llm_model.strip()
    if "::" in eff_llm_model and not eff_profile_id:
        eff_profile_id, eff_llm_model = eff_llm_model.split("::", 1)
    return await api_whisper_transcribe(
        file=file,
        model=model,
        language=language,
        max_chars=max_chars,
        single_line=single_line,
        strip_punct=bool(eff_strip),
        cal_mode=eff_cal,
        ref_text=eff_ref,
        llm_profile_id=eff_profile_id,
        llm_model=eff_llm_model,
        project_id=project_id,
        merge_short_sec=merge_short_sec,
    )


@app.post("/api/tools/subtitle/calibrate")
async def api_tools_subtitle_calibrate(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    mapped = dict(payload)
    if "reference_text" in payload and "ref_text" not in payload:
        mapped["ref_text"] = payload["reference_text"]
    if "remove_punctuation" in payload and "strip_punct" not in payload:
        mapped["strip_punct"] = payload["remove_punctuation"]
    llm_model = str(mapped.get("llm_model") or "").strip()
    if "::" in llm_model and not mapped.get("llm_profile_id"):
        pid_part, m_part = llm_model.split("::", 1)
        mapped["llm_profile_id"] = pid_part
        mapped["llm_model"] = m_part
    return await api_whisper_calibrate(mapped)


@app.post("/api/tools/subtitle/resegment")
def api_subtitle_resegment(payload: dict[str, Any] = Body(...)):
    from app.subtitle_style import split_caption_text

    rows = payload.get("cues")
    if not isinstance(rows, list) or not rows:
        raise HTTPException(status_code=400, detail="没有可重新断句的字幕")
    try:
        limit = min(24, max(4, int(payload.get("max_chars", 18))))
        short = round(max(0.0, min(3.0, float(payload.get("merge_short_sec", 0)))) * 1_000_000)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail="断句参数无效") from exc
    groups = []
    cursor = 0
    for index, row in enumerate(rows):
        a, b, text = (row.get(k) for k in ("start_us", "end_us", "text")) if isinstance(row, dict) else (None, None, None)
        if type(a) is not int or type(b) is not int or not cursor <= a < b or not isinstance(text, str) or not text.strip():
            raise HTTPException(status_code=400, detail=f"第 {index + 1} 条字幕时间或文字无效")
        cursor = b
        text = text.strip()
        if payload.get("strip_punct"):
            text = text.rstrip("，。；、,!?！？") or text
        if groups and a - groups[-1][1] <= 200_000 and min(b - a, groups[-1][1] - groups[-1][0]) < short:
            combined = groups[-1][2] + " " + text
            if len(combined) <= limit:
                groups[-1] = (groups[-1][0], b, combined)
                continue
        groups.append((a, b, text))
    cues = []
    for a, b, text in groups:
        parts = split_caption_text(text, limit) or [text]
        if b - a < len(parts) * 1000:
            parts = [text]
        offset = a
        weights = sum(map(len, parts))
        used = 0
        for part in parts:
            used += len(part)
            end = a + round((b - a) * used / weights)
            cues.append({"id": uid(), "start_us": offset, "end_us": end, "text": part, "provenance": "resegmented"})
            offset = end
    return {"cues": cues}


@app.post("/api/tools/subtitle/match-project")
async def api_tools_subtitle_match_project(
    project_id: str = Form(...),
    cues: str = Form("[]"),
    file: UploadFile | None = File(None),
    background: bool = Form(False),
) -> dict[str, Any]:
    initial = _load_project_or_404(project_id)
    try:
        parsed_cues = json.loads(cues or "[]")
        if not isinstance(parsed_cues, list):
            parsed_cues = []
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"cues JSON 格式错误：{exc}") from exc

    # Normalize cue timestamps (support seconds start/end OR microseconds start_us/end_us)
    norm_cues: list[dict[str, Any]] = []
    for c in parsed_cues:
        if not isinstance(c, dict):
            continue
        text = str(c.get("text") or "").strip()
        if not text:
            continue
        try:
            start_us = int(c["start_us"]) if "start_us" in c else int(round(float(c.get("start") or 0) * 1e6))
            end_us = int(c["end_us"]) if "end_us" in c else int(round(float(c.get("end") or 0) * 1e6))
        except (ValueError, TypeError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="字幕时间无效") from exc
        if not 0 <= start_us < end_us:
            raise HTTPException(status_code=400, detail="字幕时间无效")
        norm_cues.append(
            {
                "id": str(c.get("id") or uid()),
                "start_us": start_us,
                "end_us": end_us,
                "text": text,
                "provenance": str(c.get("provenance") or "whisper"),
            }
        )

    if not norm_cues:
        raise HTTPException(status_code=400, detail="没有可匹配的字幕")
    norm_cues.sort(key=lambda c: (c["start_us"], c["end_us"]))
    full_text = "\n".join(c["text"] for c in norm_cues)
    asr_stub = {
        "text": full_text,
        "duration_us": max((c["end_us"] for c in norm_cues), default=0),
        "words": [],
    }

    saved_path = None
    if file is not None:
        uploads_dir = store.root / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        orig_name = Path(file.filename or "audio.mp3").name
        saved_path = uploads_dir / f"{uid()[:10]}_{orig_name}"
        saved_path.write_bytes(await file.read())

    expected_input = _alignment_input(initial)

    async def work(token, update):
        proj = _load_project_or_404(project_id)
        if _alignment_input(proj) != expected_input:
            raise HTTPException(status_code=409, detail="分镜或配音已变化，请重新匹配字幕")
        original = copy.deepcopy(proj.shots)
        token.check()
        if saved_path is not None:
            update("正在读取音频和字幕时长", phase="audio_process")
            try:
                actual_us = await asyncio.to_thread(audio_duration, str(saved_path))
            except (OSError, RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="无法读取上传音频的时长") from exc
            if actual_us <= 0 or any(c["end_us"] > actual_us + 1000 for c in norm_cues):
                raise HTTPException(status_code=400, detail="字幕时间超出了录音范围")
            for cue in norm_cues:
                cue["end_us"] = min(cue["end_us"], actual_us)
            asr_stub["duration_us"] = actual_us
            update("正在按镜头定位字幕时间", phase="match")
            if not proj.shots:
                plan = build_shots_from_cues(asr_stub, norm_cues, max_shots=20)
            else:
                plan = plan_shot_alignment(asr_stub, norm_cues, proj.shots)
            await asyncio.to_thread(
                apply_alignment_plan_to_project,
                proj,
                store.project_dir(proj) / "recordings" / uid(),
                str(saved_path),
                plan,
                full_text,
                _alignment_step_progress(update, len(plan)),
            )
        else:
            update("正在将字幕分配到镜头", phase="match")
            if not proj.shots:
                offset = 0
                for index, cue in enumerate(norm_cues, 1):
                    token.check()
                    if cue["start_us"] < offset:
                        raise HTTPException(status_code=400, detail="字幕时间重叠，请调整后再匹配项目")
                    proj.shots.append(Shot(
                        text=cue["text"], duration_us=cue["end_us"] - offset,
                        subtitles=[{**cue, "start_us": cue["start_us"] - offset, "end_us": cue["end_us"] - offset}],
                    ))
                    offset = cue["end_us"]
                    update(work=(index, len(norm_cues), "条字幕"))
            else:
                durations = [shot.duration_us for shot in proj.shots]
                if any(type(duration) is not int or duration <= 0 for duration in durations):
                    raise HTTPException(status_code=400, detail="请先确定每个镜头的有效时长，或同时上传完整录音")
                if any(c["end_us"] > sum(durations) for c in norm_cues):
                    raise HTTPException(status_code=400, detail="字幕时间超出了项目时长，请同时上传完整录音")
                offset = 0
                for index, shot in enumerate(proj.shots, 1):
                    token.check()
                    end = offset + shot.duration_us
                    shot.subtitles = [
                        {**cue, "id": uid(), "start_us": max(cue["start_us"], offset) - offset,
                         "end_us": min(cue["end_us"], end) - offset}
                        for cue in norm_cues if cue["start_us"] < end and cue["end_us"] > offset
                    ]
                    offset = end
                    update(work=(index, len(proj.shots), "镜"))
                    await asyncio.sleep(0)
            if full_text and not proj.working_text.strip():
                proj.working_text = full_text
            proj.touch()

        token.check()
        update("正在写入项目的分镜和字幕", phase="write")

        def apply(latest):
            if _alignment_input(latest) != expected_input:
                raise HTTPException(status_code=409, detail="分镜或配音已变化，请重新匹配字幕")
            if latest.shots:
                for target, source, baseline in zip(latest.shots, proj.shots, original):
                    _copy_shot_result(target, source, baseline, AUDIO_RESULT_FIELDS)
            else:
                latest.shots = proj.shots
            for field in ("original_text", "working_text", "storyboard_text_hash", "storyboard_mode"):
                setattr(latest, field, getattr(proj, field))

        saved = _save_scoped_result(project_id, apply)
        update("字幕已写入分镜", phase="write")
        return {"ok": True, "project": _project_payload(saved)}

    if background:
        rec = tasks.submit("subtitle_match", work, project_id=project_id, lane="audio",
                           phase="match", initial_message="正在准备字幕匹配…")
        return {"task_id": rec["id"], "status": rec["status"], "task": rec}
    return await work(bridge.CancelToken(), lambda *_args, **_kwargs: None)


# ─────────────────────────────────────────────────────────────────────────────
# Production static frontend serving (if ../frontend/dist exists)
# ─────────────────────────────────────────────────────────────────────────────

_FRONTEND_DIST = (Path(__file__).resolve().parent.parent / "frontend" / "dist").resolve()
if _FRONTEND_DIST.is_dir():
    _ASSETS_DIR = _FRONTEND_DIST / "assets"
    if _ASSETS_DIR.is_dir():
        app.mount("/assets", StaticFiles(directory=str(_ASSETS_DIR)), name="frontend_assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail=f"API endpoint not found: /{full_path}")
        candidate = (_FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and _FRONTEND_DIST in candidate.parents:
            return FileResponse(path=str(candidate))
        index_html = _FRONTEND_DIST / "index.html"
        if index_html.is_file():
            return FileResponse(path=str(index_html))
        raise HTTPException(status_code=404, detail="Frontend index.html not found")
