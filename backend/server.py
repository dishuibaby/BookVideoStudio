from __future__ import annotations

import asyncio
import base64
import copy
from heapq import nlargest
import hmac
import io
from itertools import chain
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import mimetypes
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
from contextlib import asynccontextmanager
from collections import Counter, OrderedDict
from dataclasses import replace
from difflib import SequenceMatcher
from functools import cache, lru_cache, partial
from pathlib import Path
from weakref import WeakKeyDictionary
from typing import Any
from urllib.parse import quote, urlsplit

import core_bridge as bridge
import httpx
from project_copy import import_project_copy
from project_validation import (
    ProjectDataError,
    decode_project_snapshot,
    parse_project_snapshot,
    project_issues,
    require_valid_project,
)
from studio_cover import (
    COVER_FIXED_BACKGROUNDS,
    COVER_DEMO_REFS,
    COVER_TITLE_STYLES,
    choose_cover_preset,
    cover_text_lines,
    cover_typeset_font,
    typeset_cover,
    CoverStyle,
    CoverImageAPI,
    cover_request_prompt,
    cover_style_options,
    crop_cover_to_3x4,
    resolve_cover_style,
    overlay_project_titles,
    prepend_cover_frame,
)
from studio_jianying_assets import apply_visual_assets, asset_choices, enable_cached_fonts
from studio_archive import (
    archive_draft_audio,
    archive_project_assets,
    archive_shots,
    ensure_project_archive_directory,
    project_archive_directory,
    sync_materials_archive_directory,
    sync_project_archive_directory,
)
from studio_storage import absolute_directory, schedule_migration, storage_status
from studio_queue import FairSlots
from studio_queue_dispatch import QueueDispatch
from studio_project_queue import ProjectQueue
from core_bridge import (
    get_image_profile,
    get_profile,
    get_profile_by_id,
    get_tts_profile,
    llm_choices_for_client,
    list_profiles,
    prompts,
    sanitize_profile_for_client,
    store,
    tasks,
)
import hashlib
import studio_copy_pipeline as copy_pipeline
import recreation_metrics
import studio_book_recreation as book_recreation
import studio_copy_library as copy_library
import studio_wenpp
from types import SimpleNamespace
from routers.events import create_events_router
from routers.copy_library import create_copy_library_router, resolve_copy_progress
from routers.tools import create_tools_router

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.comment_templates import (
    COMMENT_GUIDE_CATEGORIES,
    DEFAULT_COMMENT_TEMPLATES,
    render_comment_guide,
    sample_comment_templates,
)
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
    validate_subtitles,
)
from app.bgm_library import resolve_project_bgm
from app.draft import DEFAULT_DISCLAIMER_OPACITY, build_draft, draft_picture_issue, validate_project as validate_draft_project
from app.draft_state import draft_content_hash
from app.dynamics import ANIMATIONS, DEFAULT_ANIMATIONS, KEYFRAME_MOTIONS, normalize_dynamics
from app.image_prompt_safety import neutralize_for_content_review
from app import intake as intake_service, model_costs
from app.bailian_asr import (
    BAILIAN_ASR_MODELS,
    BAILIAN_ASR_SECRET_REF,
    DEFAULT_BAILIAN_ASR_MODEL,
    DEFAULT_BAILIAN_BASE_URL,
    bailian_model_meta,
    get_bailian_asr_config,
    normalize_bailian_base_url,
    save_bailian_asr_config,
    transcribe_bailian_filetrans,
    transcribe_bailian_local_file,
)
from app.intake import (
    video_reference,
    bootstrap_local_intake_keys,
    classify_video_category,
    extract_video_via_hhm,
    get_intake_config,
    DOUBAO_ASR_SECRET_REF,
    HENGHENGMAO_SECRET_REF,
    save_intake_config,
    transcribe_via_doubao_asr,
)
from app.media import audio_duration, compose_frame, concat_audio, managed_copy, media_file_digest
from app.paragraph_storyboard import (
    ECONOMY_MODE,
    NATURAL_PARAGRAPH_MODE,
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
    Uncertain,
    profile_for_kind,
    profile_supports_kind,
    size_for,
)
from app.speech_safety import (
    apply_pronunciation_map,
    extract_pronunciation_map,
    neutralize_for_tts_review,
    normalize_pronunciation_map,
    normalize_tts_text,
)
from app.stepfun_compat import (
    image_options,
    image_prompts_response_format,
    llm_input_variants,
    storyboard_id_response_format,
    structured_llm,
    title_response_format,
)
from app.storyboard_policy import (
    clean_storyboard_narration,
    content_char_count,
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
    split_caption_text,
    validate_subtitle_style,
)
from app.title_results import (
    TITLE_OUTPUT_CONTRACT,
    TITLE_SYSTEM_PROMPT,
    cached_titles,
    parse_titles,
)
from app.whisper_asr import (
    DEFAULT_WHISPER_MODEL,
    DEFAULT_WHISPER_TRANSCRIPTION_PATH,
    DEFAULT_WHISPER_MODELS_PATH,
    DEFAULT_WHISPER_URL,
    WHISPER_MODEL_PRESETS,
    align_shot_subtitle_times,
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

queue_dispatch = QueueDispatch(tasks, lambda kind, args: _queue_fingerprint(kind, args),
                               lambda row: _reconcile_queue_task(row), lambda kind, args: _prepare_queue_request(kind, args),
                               lambda row: _resume_queue_provider(row))
project_queue = ProjectQueue(tasks, lambda *args, **kwargs: _project_queue_inputs(*args, **kwargs),
                             lambda *args: _submit_project_step(*args))


@asynccontextmanager
async def lifespan(_app):
    await asyncio.to_thread(store.recover_project_imports)
    enable_cached_fonts(store.setting("asset_library_root", ""))
    await asyncio.to_thread(store.repair_project_mirrors)
    await asyncio.to_thread(tasks.recover)
    loop = asyncio.get_running_loop()
    dirty_archives = set()
    _app.state.storage_restarting = False
    _app.state.storage_writes = 0

    def queue_archive(pid):
        if _app.state.storage_restarting or pid in project_deletions:
            return
        if any(task["type"] == "material_archive" for task in tasks.active_for_project(pid)):
            dirty_archives.add(pid)
            return

        async def work(token, update):
            try:
                while True:
                    dirty_archives.discard(pid)
                    result = await asyncio.to_thread(_archive_latest_materials, pid, token, update)
                    if pid not in dirty_archives:
                        return result
            finally:
                dirty_archives.discard(pid)

        try:
            tasks.submit("material_archive", work, project_id=pid, lane="archive", operation="materials",
                         initial_message="正在检查成品素材…")
        except bridge.TaskBusy:
            bridge.logger.warning("Unable to queue material archive for project %s", pid)

    store.on_materials_saved = lambda pid: loop.call_soon_threadsafe(queue_archive, pid)
    tasks.on_plan_change = lambda: loop.call_soon_threadsafe(project_queue.notify)
    queue_driver = None
    try:
        tasks.resume()
        await queue_dispatch.restore()
        queue_driver = asyncio.create_task(project_queue.run(lambda: _app.state.storage_restarting))
        yield
    finally:
        store.on_materials_saved = None
        tasks.on_plan_change = None
        if queue_driver is not None:
            queue_driver.cancel()
            await asyncio.gather(queue_driver, return_exceptions=True)
        await tasks.suspend()


app = FastAPI(title="BingVBox Workbench API", version="1.0.0", lifespan=lifespan)
app.state.storage_writes = 0
app.state.storage_restarting = False
DEV_ORIGINS = ["http://127.0.0.1:5173", "http://localhost:5173"]

_OPS_LOG_DIR = Path(__file__).resolve().parent.parent / "data" / "logs"
_OPS_LOG_DIR.mkdir(parents=True, exist_ok=True)
_ops_logger = logging.getLogger("bingvbox.operations")
_ops_logger.setLevel(logging.INFO)
_ops_logger.propagate = False
if not _ops_logger.handlers:
    _ops_handler = RotatingFileHandler(
        _OPS_LOG_DIR / "operations.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    _ops_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    _ops_logger.addHandler(_ops_handler)


def _sanitize_audit_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    keys = ("task_id", "mode", "source_mode", "stage", "hook_index", "variant_index", "episode_index", "force_adopt", "regenerate", "reuse_outline")
    out: dict[str, Any] = {}
    for k in keys:
        if k in data:
            out[k] = data[k]
    if data.get("quick_tune"):
        out["quick_tune"] = str(data["quick_tune"])[:80]
    return out


@app.middleware("http")
async def audit_operations_and_errors(request: Request, call_next):
    path = request.url.path
    method = request.method
    is_write = method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/")
    summary: dict[str, Any] = {}
    if is_write and path != "/api/session":
        try:
            body_bytes = await request.body()
            if body_bytes and len(body_bytes) <= 200_000 and "application/json" in (request.headers.get("content-type") or ""):
                summary = _sanitize_audit_payload(json.loads(body_bytes))
        except Exception:
            summary = {}
    t0 = time.monotonic()
    try:
        response = await call_next(request)
    except Exception as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        _ops_logger.error("EXC %s %s %dms params=%s err=%s", method, path, elapsed_ms, json.dumps(summary, ensure_ascii=False), repr(exc))
        raise
    elapsed_ms = int((time.monotonic() - t0) * 1000)
    if (is_write and path != "/api/session") or response.status_code >= 400:
        detail = ""
        if response.status_code >= 400:
            try:
                body_chunks = [chunk async for chunk in response.body_iterator]
                raw_body = b"".join(body_chunks)
                response = Response(
                    content=raw_body,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    media_type=response.media_type,
                )
                parsed = json.loads(raw_body.decode("utf-8", errors="ignore"))
                if isinstance(parsed, dict):
                    detail = str(parsed.get("detail") or parsed.get("message") or "")[:240]
            except Exception:
                detail = ""
        level = _ops_logger.warning if response.status_code >= 400 else _ops_logger.info
        level(
            "%s %s status=%s %dms params=%s detail=%s",
            method, path, response.status_code, elapsed_ms,
            json.dumps(summary, ensure_ascii=False),
            detail,
        )
    return response
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
SESSION_COOKIE = "bingvbox_studio_session"
SESSION_KEY = secrets.token_bytes(32)
SESSION_SECONDS = 8 * 60 * 60
BGM_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
BGM_INCOMING_DIR = "incoming"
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
    match = re.fullmatch(r"/api/projects/((?:copy-)?[a-f0-9]{32})(/.*)?", path)
    if match and copy_library.is_copy_document(match[1]):
        suffix = match[2] or ""
        allowed = (not suffix and request.method in {"GET", "PUT"}) or (
            suffix.startswith("/copy/") and request.method in {"GET", "POST"}
        )
        if not allowed:
            return JSONResponse({"detail": "这是文案创作资料，请从文案库打开"}, status_code=404)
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


@app.middleware("http")
async def wait_for_storage_restart(request: Request, call_next):
    if (request.method not in {"POST", "PUT", "PATCH", "DELETE"}
            or request.url.path in {"/api/session", "/api/storage/restart", "/api/system/restart"}):
        return await call_next(request)
    if app.state.storage_restarting:
        return JSONResponse({"detail": "正在重启工作台并迁移数据，请稍后重试"}, status_code=503)
    app.state.storage_writes += 1
    try:
        return await call_next(request)
    finally:
        app.state.storage_writes -= 1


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


def _task_submission(record: dict[str, Any]) -> dict[str, Any]:
    return {"task_id": record["id"], "status": record["status"], "task": record}


def _load_project_or_404(pid: str, *, track_changes=True) -> Project:
    try:
        return store.load(pid) if track_changes else store.load(pid, track_changes=False)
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
    source_values = {"image": img, "audio": aud,
                     "image_history": s["image_history"] if isinstance(s.get("image_history"), list) else []}
    for alias, canonical in SHOT_ALIAS_PAIRS:
        s[alias] = source_values[canonical] if canonical in source_values else str(s.get(canonical) or "")
    s["image_url"] = _media_url_for(img)
    s["audio_url"] = _media_url_for(aud)
    s["duration"] = round(dur_us / 1e6, 2) if dur_us else 0.0
    if aud:
        entry = bridge.latest_material_entry(s.get("audio_history"), aud) or {}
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


def _shared_music_directory():
    root = store.setting("asset_library_root", "")
    return Path(root).resolve() / "music" if root else None


def _project_music_file(project, value):
    if not isinstance(value, str) or not value:
        return None
    path = Path(value).resolve()
    shared = _shared_music_directory()
    local = store.project_dir(project).resolve() / "bgm"
    if path.suffix.lower() in BGM_EXTENSIONS and path.is_file() and (
        _is_selectable_bgm(path, local) or (shared is not None and path.parent == shared)
    ):
        return path
    return None


def _music_playlist(project):
    return store.setting("studio_bgm_playlist:" + project.id, [])


def _cached_music_path(filename):
    root = _shared_music_directory()
    if not root or not isinstance(filename, str) or Path(filename).name != filename:
        return None
    path = (root / filename).resolve()
    return path if path.parent == root and path.is_file() and path.suffix.lower() in BGM_EXTENSIONS else None


@app.get("/api/assets/music")
def api_shared_music():
    root = _shared_music_directory()
    if not root or not root.is_dir():
        return {"tracks": []}
    names_path = root.parent / "music-index.json"
    names = json.loads(names_path.read_text(encoding="utf-8")) if names_path.is_file() else {}
    aliases = store.setting("studio_music_titles", {})
    tracks = []
    for path in sorted(root.iterdir()):
        if not _cached_music_path(path.name):
            continue
        label = names.get(path.name) or ""
        if not label or re.fullmatch(r"[0-9a-fA-F]{24,}", label):
            label = f"缓存配乐 {len(tracks) + 1:03d}"
        tracks.append({"path": str(path), "name": aliases.get(path.name) or label, "filename": path.name})
    return {"tracks": tracks}


@app.put("/api/assets/music/title")
def api_rename_cached_music(payload: dict[str, Any] = Body(...)):
    path = _cached_music_path(payload.get("filename"))
    title = str(payload.get("title") or "").strip()
    if not path or not title or len(title) > 100:
        raise HTTPException(status_code=400, detail="请填写 1～100 字的配乐名称")
    titles = store.setting("studio_music_titles", {})
    titles[path.name] = title
    store.set_setting("studio_music_titles", titles)
    return {"filename": path.name, "title": title}


def _disclaimer_opacity(project):
    return store.setting("studio_disclaimer_opacity:" + project.id, DEFAULT_DISCLAIMER_OPACITY)


def _validated_disclaimer_opacity(value):
    if type(value) not in (float, int) or not 0 <= value <= 1:
        raise HTTPException(status_code=400, detail="免责声明不透明度须为 0%～100%")
    return value


def _project_cost(p: Project) -> dict[str, Any]:
    refs = model_costs.clean_refs((p.intake_info or {}).get("transcription_cost_attempts"))
    relation = store.setting(f"{copy_library.LINKS}:{p.id}", {})
    active = copy_library.linked_state(relation)["active"] or {}
    document_id = str(active.get("document_id") or "")
    linked_origin = ""
    linked_refs = []
    entities = [p.id]
    if copy_library.is_copy_document(document_id):
        entities.append(document_id)
        linked_refs = model_costs.transcription_refs(store, [document_id]).get(document_id, [])
        meta = store.setting(f"{copy_library.META}:{document_id}", {})
        linked_origin = meta.get("origin_project_id", "") if isinstance(meta, dict) else ""
    summaries = model_costs.CostSummaries(store, entity_ids=entities, transcription_refs=[*refs, *linked_refs])
    return summaries.project(p.id, transcription_refs=refs, linked_document=document_id,
                             linked_origin=linked_origin, linked_refs=linked_refs)


def _project_payload(p: Project) -> dict[str, Any]:
    metadata_keys = (
        "studio_cover", "studio_disclaimer_opacity", "studio_bgm_playlist", "studio_visual_assets",
        "studio_cover_draft", "studio_wenpp_check", "project_llm", "studio_llm_models",
        "studio_archive_root", "studio_archive_path", "studio_archive_dir",
        "studio_book_recreation",
    )
    metadata = store.read_settings(
        *(f"{key}:{p.id}" for key in metadata_keys), store.copy_review_key(p.id), "copy_strict_wenpp_gate",
    )

    def setting(key, default):
        return metadata.get(f"{key}:{p.id}", default)

    snap = p.snapshot()
    snap["cost"] = _project_cost(p)
    intake_info = p.intake_info if isinstance(p.intake_info, dict) else {}
    if copy_library.is_copy_document(p.id):
        snap["source_video"] = intake_info.get("source_video") or {}
    else:
        snap["source_video"] = video_reference(intake_info)
    if store.project_mirror_pending(p.id):
        snap["mirror_sync_pending"] = True
    cover_file = store.root / "projects" / p.id / "cover" / "cover.png"
    cover_state = _normalize_cover_state(p, setting("studio_cover", {}))
    active_cover = _find_cover(cover_state["history"], cover_state["active"])
    snap["cover_image"] = active_cover["path"] if active_cover else str(cover_file) if cover_file.is_file() else ""
    snap["cover_url"] = _media_url_for(snap["cover_image"])
    cover_3x4 = (active_cover.get("path_3x4") or "") if active_cover else ""
    snap["cover_image_3x4"] = cover_3x4 if _file_exists(cover_3x4) else ""
    snap["cover_url_3x4"] = _media_url_for(snap["cover_image_3x4"])
    snap["disclaimer_opacity"] = setting("studio_disclaimer_opacity", DEFAULT_DISCLAIMER_OPACITY)
    snap["bgm_playlist"] = setting("studio_bgm_playlist", [])
    snap["visual_assets"] = setting("studio_visual_assets", {})
    snap["book_recreation_brief"] = setting("studio_book_recreation", {})
    snap["cover_history"] = cover_state["history"]
    snap["cover_id"] = active_cover["id"] if active_cover else ""
    snap["cover_config"] = active_cover.get("config", {}) if active_cover else {}
    snap["cover_draft"] = setting("studio_cover_draft", {})
    snap["cover_first_frame"] = bool(cover_state.get("first_frame"))
    bgm_folder = store.root / "projects" / p.id / "bgm"
    snap["bgm_options"] = [{"path": str(path), "name": path.name.partition("-")[2] or path.name}
                           for path in bgm_folder.glob("*") if path.is_file() and path.suffix.lower() in BGM_EXTENSIONS
                           and _is_selectable_bgm(path.resolve(), bgm_folder.resolve())]
    snap["copy_review"] = store.copy_review(p.id, _copy_text_for_review(p), settings=metadata)
    snap["wenpp_check"] = _wenpp_state_for_project(p, setting("studio_wenpp_check", {}) or {})
    if (snap["copy_review"] and _copy_strict_wenpp_gate_enabled(metadata)
            and not _wenpp_passed(snap["wenpp_check"])):
        snap["copy_review"] = {}
    title_text = _video_title_text(p)
    snap["video_titles_stale"] = bool(title_text and (p.hook_title.strip() or p.person_name.strip())
                                      and p.title_source_hash != digest(title_text))

    w, h, invalid_canvas = _canvas_dimensions(snap)
    snap.update(width=w, height=h)
    if invalid_canvas:
        snap["data_warning"] = "项目画布数据有误，请重新选择比例并保存"
    issues = project_issues(p)
    if issues:
        snap["data_warning"] = "；".join(issues)
        snap["structure_repair_required"] = bool(getattr(p, "_structure_warnings", []))
    snap["llm_profile_id"] = setting("project_llm", "")
    if not copy_library.is_copy_document(p.id):
        links = copy_library.linked_state(store.setting(f"{copy_library.LINKS}:{p.id}", {}))
        doc_id = (links.get("active") or {}).get("document_id") or (links.get("documents") or [None])[-1]
        if doc_id:
            rep = store.setting(f"{copy_library.LATEST_REPORT}:{doc_id}", None)
            rep_draft = rep.get("draft") if isinstance(rep, dict) else None
            if isinstance(rep_draft, dict) and rep_draft.get("hooks"):
                hooks = list(rep_draft["hooks"])
                opening = re.split(r"\r?\n[ \t]*\r?\n", p.working_text.lstrip(), maxsplit=1)[0].strip()
                snap["linked_recreation_candidate"] = {
                    "document_id": doc_id,
                    "hooks": hooks,
                    "hook_labels": list(rep_draft.get("hook_labels") or []),
                    "titles": list(rep_draft.get("titles") or []),
                    "cover_subtitles": list(rep_draft.get("cover_subtitles") or []),
                    "hook_index": next((idx for idx, hook in enumerate(hooks) if hook.strip() == opening), None),
                }
    snap["llm_models"] = setting("studio_llm_models", {})
    snap["archive_root"] = setting("studio_archive_root", "")
    snap["archive_path"] = setting("studio_archive_path", "")
    snap["archive_dir"] = setting("studio_archive_dir", "")
    for item in reversed(p.exports or []):
        saved_path = item.get("path") if isinstance(item, dict) else ""
        if isinstance(saved_path, str) and saved_path and Path(saved_path).is_absolute():
            stale = bool(issues)
            if not stale:
                try:
                    _, current_hash = _studio_draft_inputs(p, cover_state)
                    stale = item.get("content_hash") != current_hash
                except (OSError, ValueError):
                    stale = True
            snap["latest_export"] = {
                "path": saved_path,
                "exists": _file_exists(Path(saved_path) / "draft_content.json"),
                "stale": stale,
            }
            break
    speed = snap.get("speed")
    alias_values = {
        "ratio": str(snap.get("ratio") or "9:16"),
        "intake_info": snap["intake_info"] if isinstance(snap.get("intake_info"), dict) else {},
        "person_name_enabled": bool(snap.get("person_name_enabled", False)),
        "disclaimer_enabled": bool(snap.get("disclaimer_enabled", False)),
        "speed": speed if type(speed) in (int, float) and math.isfinite(speed) else 1.0,
    }
    for canonical, aliases in _PROJECT_FIELD_ALIASES.items():
        if canonical not in _PROJECT_INPUT_ONLY_ALIAS_FIELDS:
            value = alias_values[canonical] if canonical in alias_values else str(snap.get(canonical) or "")
            snap.update(dict.fromkeys(aliases, value))
    snap["orientation"] = "landscape" if w > h else "portrait"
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
    snap["storyboard_stale"] = bool(p.shots and p.storyboard_text_hash and p.storyboard_text_hash != digest(p.working_text))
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


COVER_TEXT_DIRECTIONS = {"auto": "", "horizontal": "横排", "vertical": "竖排"}
COVER_TEXT_POSITIONS = {
    "auto": "", "top-left": "左上", "top-center": "上方居中", "upper-middle": "上半部分居中（位于画面中上部安全区内）",
    "top-right": "右上", "middle-left": "左侧居中", "middle-center": "画面正中", "middle-right": "右侧居中",
    "lower-middle": "下半部分居中（位于画面中下部安全区内）", "bottom-left": "左下", "bottom-center": "下方居中",
    "bottom-right": "右下", "custom": "",
}
COVER_LAYOUT_FIELDS = ("title_layout", "subtitle_layout")


def _cover_text_layout(payload, field):
    raw = payload.get(field)
    if raw is None:
        return {"direction": "auto", "position": "auto"}
    if not isinstance(raw, dict):
        raise ValueError("标题排版设置无效")
    direction = str(raw.get("direction") or "auto")
    position = str(raw.get("position") or "auto")
    if direction not in COVER_TEXT_DIRECTIONS or position not in COVER_TEXT_POSITIONS:
        raise ValueError("标题方向或位置无效")
    layout = {"direction": direction, "position": position}
    if position == "custom":
        for key in ("left", "top"):
            value = raw.get(key)
            if type(value) not in (int, float) or not 0 <= value <= 90:
                raise ValueError("标题距左侧和上部的位置须为 0～90%")
            layout[key] = value
    return layout


def _cover_layout_instruction(layout, label):
    direction = COVER_TEXT_DIRECTIONS[layout["direction"]]
    position = COVER_TEXT_POSITIONS[layout["position"]]
    if layout["position"] == "custom":
        position = f"文字块左上角距画布左边约 {layout['left']}%、距画布上边约 {layout['top']}%"
    instructions = [part for part in (direction, position) if part]
    return f"{label}排版要求：" + "，".join(instructions) if instructions else ""


COVER_NO_TEXT = "生成完全无字的封面。禁止出现主标题、副标题、分集标签、可见文字、数字、印章或水印。此要求优先于其他指令。"


def _build_cover_prompt(
    project: Project,
    scene_desc: str,
    style: CoverStyle,
    title_raw: str,
    subtitle_raw: str,
    tag_raw: str = "",
    *,
    layouts: dict | None = None,
    typeset: bool = False,
    no_text: bool = False,
) -> str:
    style_key = style.key
    if no_text:
        return "\n".join((
            f"短视频竖版封面，画面主体内容：{scene_desc.strip()}。",
            f"参考「{style.name}」的构图、配色和光影，忽略其排字相关描述：{style.description}。",
            "主要人物或物件留在 9:16 画面中间的 3:4 安全区，保证裁剪后完整可见。",
            COVER_NO_TEXT,
        ))
    typography = style.typography if not typeset else ""
    title_layout, subtitle_layout = (_cover_text_layout(layouts or {}, field) for field in COVER_LAYOUT_FIELDS)
    title_fmt = "\n".join(cover_text_lines(title_raw, style, title_layout))
    subtitle_lines = cover_text_lines(subtitle_raw, style, subtitle_layout, subtitle=True)
    subtitle = "\n".join(subtitle_lines)
    tag = str(tag_raw or "").strip()

    parts = [f"短视频高点击封面海报设计。画面主体内容（以实际文案为准）：{scene_desc.strip()}。"]
    if typography:
        parts.append(
            f"把「{style.name}」的画面质感（{style.description}）与标题风格融合在同一构图内，"
            f"借人物、天光、纹理和留白决定字的位置与明暗，文字层以这份规则为准：{typography}。"
        )
        parts.append("可用明暗、色彩、大小或笔势突出最具意义的词；双星号为可选强调标记，成图省略星号。")
    elif style_key == "monochrome_gold":
        parts.append(f"封面采用「{style.name}」：{style.description}。影像保持黑白，金色用于标题。")
    elif style.inherit_project_style:
        proj_style_name = project_style(project, prompts, store).get("name", "默认画风")
        parts.append(
            f"视觉画风请融合当前项目画风「{proj_style_name}」进行统一渲染，排版布局参考「{style.name}」：{style.description}。"
        )
    else:
        parts.append(f"封面采用「{style.name}」：{style.description}。")
    if style_key == "sky_calligraphy" and not typography:
        parts.append(
            "【晴空墨韵专属重点显示规则】画面必须保持上半部清透浅蓝天空留白（文字区）+ 下半部实景大片仰拍构图；"
            "主标题采用浓墨黑雄浑粗笔毛笔书法，若主标题中包含中文双引号“……”内的词语，必须保留双引号并以朱砂深红加大加粗高亮显示；"
            "若主标题未带双引号，请自动选取最具反差或悬念的 2–4 字核心关键词加上中文双引号“……”并用朱砂深红高亮。"
            "主标题末行右侧紧跟小号深红圆括号分集标签（如“（上集）”），主标题右侧点缀一枚朱红古风篆书印章；"
            "主标题正下方拉一条两头渐细的朱红毛笔飞白分割横线，横线下方居中排布 1–2 行小号浓墨黑毛笔体副标题。"
        )
    text_specs: list[str] = []
    if title_fmt:
        if "\n" in title_fmt:
            lines = title_fmt.splitlines()
            unit = "列" if title_layout["direction"] == "vertical" else "行"
            line_desc = " / ".join(f"第{i+1}{unit}「{line}」" for i, line in enumerate(lines))
            text_specs.append(f"主标题按以下文字分成{len(lines)}{unit}排版：{line_desc}，字号超大醒目、笔画完整准确")
        else:
            text_specs.append(f"主标题「{title_fmt}」，字号超大醒目、笔画完整准确")
        if title_instruction := _cover_layout_instruction(title_layout, "主标题"):
            text_specs.append(title_instruction)
        if tag:
            text_specs.append(
                f"在主标题旁边（紧跟主标题末尾或主标题正旁侧）排版小号分集标签「{tag}」，作为主标题组合的有机组成部分，风格与主标题协调"
            )
    elif tag:
        text_specs.append(f"醒目小号标签「{tag}」")
    if subtitle:
        subtitle_position = ""
        if subtitle_layout["position"] == "auto":
            subtitle_position = "，放在主标题附近" if style_key == "monochrome_gold" else "，排布在主标题下方"
        unit = "列" if subtitle_layout["direction"] == "vertical" else "行"
        rendered = " / ".join(f"第{i + 1}{unit}「{line}」" for i, line in enumerate(subtitle_lines))
        text_specs.append(f"副标题按以下文字排版：{rendered}{subtitle_position}，字号小于主标题且清晰易读")
        if subtitle_instruction := _cover_layout_instruction(subtitle_layout, "副标题"):
            text_specs.append(subtitle_instruction)
    if any(layout["direction"] != "auto" or layout["position"] != "auto"
           for layout in (title_layout, subtitle_layout)):
        parts.append("用户指定的标题方向和位置优先。主副标题留出间距，避开人物五官，文字完整留在画面内。")
    if typeset:
        parts.append("只生成不含文字的底图。在所选标题位置预留空间和清晰背景。不要排印任何字、数字、标记或印章。此条优先于风格描述。")
    elif text_specs:
        parts.append("封面文字直接由AI生图一次性精致渲染在画面中（无需后期加字）：" + "；".join(text_specs) + "。")
    parts.append(
        "【硬性排版安全区与边距要求】封面所有文字（主标题、副标题、分集标签）四周必须与画布边缘保持充足安全边距（左右留白至少占画宽 8%～10%，上下不得贴边）；"
        "画面按 9:16 竖屏生成，所有文字必须完整集中在中间 3:4 居中裁切安全区内（纵向约 16%～84% 高度范围内），"
        "严禁将文字放到最顶部或最底部边缘，确保后续居中裁剪为 3:4 封面时所有标题文字完整可见且不贴边。"
    )
    parts.append(
        "严格禁止出现任何视频播放按钮、白色圆形播放三角形图标、博主昵称、账号头像、平台Logo、点赞图标、水印或手机边框；所有中文汉字必须工整准确无乱码错字。"
    )
    return "\n".join(parts)


def _normalize_ai_storyboard(shots: list[Shot], text: str, *, compact: bool = False,
                             char_range: tuple[int, int] | None = None) -> list[Shot]:
    if not shots:
        return shots
    policy = storyboard_policy_for_text(text, compact=compact, char_range=char_range)
    end = first_sentence_end(text)
    if policy.keep_opening and shots[0].source_range != [0, end]:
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
    shots = normalize_long_shots(shots, max_chars=policy.max_shot_chars, keep_opening=policy.keep_opening)
    minimum = policy.min_shot_chars if char_range else max(15, int(policy.min_shot_chars * 0.75))
    normalized = normalize_short_shots(shots, min_chars=minimum, max_chars=policy.max_shot_chars,
                                       keep_opening=policy.keep_opening)
    if "".join(shot.text for shot in normalized) != text:
        raise ValueError("自适应分镜未能完整覆盖原文，未采用本次结果")
    return normalized


def _clamp_shots_to_range(shots: list[Shot], max_shots: int, *, max_chars: int | None = None,
                          keep_opening: bool = True) -> list[Shot]:
    out = list(shots)
    limit = max(1, int(max_shots))
    while len(out) > limit and len(out) > 1:
        # Keep the opening sentence independent whenever limit >= 2.
        start_idx = 1 if keep_opening and (max_chars is not None or (limit >= 2 and len(out) > 2)) else 0
        if start_idx >= len(out) - 1:
            break
        best = min(
            range(start_idx, len(out) - 1),
            key=lambda i: content_char_count(out[i].text + out[i + 1].text),
        )
        a, b = out[best], out[best + 1]
        if max_chars is not None and content_char_count(a.text + b.text) > max_chars:
            break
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


def _pick_folder_dialog(initial_dir: str = "") -> str:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        raise RuntimeError("当前运行环境不支持系统文件夹选择弹窗") from exc

    init_path = ""
    raw = str(initial_dir or "").strip()
    if raw:
        candidate = Path(raw)
        if candidate.is_dir():
            init_path = str(candidate)
        elif candidate.parent.is_dir():
            init_path = str(candidate.parent)

    root = tk.Tk()
    try:
        root.withdraw()
        root.attributes("-topmost", True)
        root.update()
        selected = filedialog.askdirectory(
            parent=root,
            title="选择剪映草稿目录",
            initialdir=init_path or None,
        )
        return str(selected or "").strip()
    finally:
        root.destroy()


@app.post("/api/system/pick-folder")
async def api_system_pick_folder(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    try:
        selected = await asyncio.to_thread(_pick_folder_dialog, str(payload.get("initial_dir") or ""))
    except RuntimeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"path": selected}


_PYJY_ANIM_CATALOG_CACHE: dict[str, list[dict[str, str]]] | None = None


def _all_pyjy_animation_catalog() -> dict[str, list[dict[str, str]]]:
    global _PYJY_ANIM_CATALOG_CACHE
    if _PYJY_ANIM_CATALOG_CACHE is not None:
        return _PYJY_ANIM_CATALOG_CACHE
    try:
        import pyJianYingDraft as jy

        catalog = {
            "group_animations": [{"value": m.name, "label": m.name.replace("_", " ")} for m in jy.GroupAnimationType],
            "text_intros": [{"value": m.name, "label": m.name.replace("_", " ")} for m in jy.TextIntro],
            "text_outros": [{"value": m.name, "label": m.name.replace("_", " ")} for m in jy.TextOutro],
            "text_loops": [{"value": m.name, "label": m.name.replace("_", " ")} for m in jy.TextLoopAnim],
        }
    except Exception:
        catalog = {
            "group_animations": [{"value": k, "label": v} for k, v in DEFAULT_ANIMATIONS.items()],
            "text_intros": [],
            "text_outros": [],
            "text_loops": [],
        }
    _PYJY_ANIM_CATALOG_CACHE = catalog
    return catalog


def _visible_jianying_options(settings=None) -> dict[str, list[str]]:
    catalog = _all_pyjy_animation_catalog()
    saved = store.setting("visible_jianying_options", None) if settings is None else settings.get("visible_jianying_options")
    defaults = {
        "group_animations": list(DEFAULT_ANIMATIONS.keys()),
        "text_intros": [],
        "text_outros": [],
        "text_loops": [],
    }
    if not isinstance(saved, dict):
        return defaults
    result: dict[str, list[str]] = {}
    for key, fallback in defaults.items():
        allowed = {item["value"] for item in catalog.get(key, [])}
        raw = saved.get(key)
        if not isinstance(raw, list):
            result[key] = list(fallback)
        else:
            seen: set[str] = set()
            result[key] = [
                str(v)
                for v in raw
                if isinstance(v, str) and v in allowed and not (v in seen or seen.add(v))
            ]
    return result


def _jianying_options(visible=None) -> dict[str, list[dict[str, str]]]:
    catalog = _all_pyjy_animation_catalog()
    if visible is None:
        visible = _visible_jianying_options()
    vis_sets = {k: set(v) for k, v in visible.items()}
    return {
        "subtitle_fonts": [{"label": lbl, "value": val} for lbl, val in SUBTITLE_FONT_OPTIONS],
        "dynamics_animations": [item for item in catalog["group_animations"] if item["value"] in vis_sets["group_animations"]],
        "dynamics_motions": [{"value": k, "label": v} for k, v in KEYFRAME_MOTIONS.items()],
        "text_intros": [item for item in catalog["text_intros"] if item["value"] in vis_sets["text_intros"]],
        "text_outros": [item for item in catalog["text_outros"] if item["value"] in vis_sets["text_outros"]],
        "text_loops": [item for item in catalog["text_loops"] if item["value"] in vis_sets["text_loops"]],
    }


_COVER_STYLE_SETTINGS = (
    "custom_cover_styles", "custom_cover_title_styles", "removed_cover_styles",
    "default_cover_style", "cover_style_pools", "cover_style_order", "hidden_cover_styles",
)


def _cover_style_catalog(saved=None):
    if saved is None:
        saved = store.read_settings(*_COVER_STYLE_SETTINGS)
    removed = saved.get("removed_cover_styles") or {}
    visuals = [item for item in cover_style_options(saved.get("custom_cover_styles"))
               if item["key"] not in removed.get("visual", [])]
    raw_order = saved.get("cover_style_order")
    if isinstance(raw_order, list) and raw_order:
        by_key = {item["key"]: item for item in visuals}
        ordered = []
        seen = set()
        for key in raw_order:
            if isinstance(key, str) and key in by_key and key not in seen:
                ordered.append(by_key[key])
                seen.add(key)
        ordered.extend(item for item in visuals if item["key"] not in seen)
        visuals = ordered
    hidden_set = {key for key in (saved.get("hidden_cover_styles") or []) if isinstance(key, str)}
    visuals = [{**item, "hidden": item["key"] in hidden_set} for item in visuals]
    visible_visuals = [item for item in visuals if not item["hidden"]]
    default_candidates = visible_visuals or visuals
    titles = [
        *COVER_TITLE_STYLES,
        *({**entry, "is_custom": True, "demo_url": COVER_DEMO_REFS.get(entry.get("demo_ref"), "")}
          for entry in (saved.get("custom_cover_title_styles") or []) if isinstance(entry, dict)),
    ]
    default = saved.get("default_cover_style")
    return {
        "cover_styles": visuals,
        "cover_title_styles": [item for item in titles if item["key"] not in removed.get("title", [])],
        "default_cover_style": next(
            (item["key"] for item in default_candidates if default in (item["key"], item["name"])),
            default_candidates[0]["key"] if default_candidates else "",
        ),
        "cover_style_pools": saved.get("cover_style_pools") or {},
        "cover_style_order": [item["key"] for item in visuals],
        "hidden_cover_styles": [item["key"] for item in visuals if item["hidden"]],
    }


def _selected_cover_style(key, catalog):
    item = next((item for item in catalog["cover_styles"] if item["key"] == key), None)
    return CoverStyle(*(item[field] for field in CoverStyle._fields)) if item else resolve_cover_style("auto_style")


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    categories = [{"key": k, "name": v[0]} for k, v in CATEGORIES.items()]
    custom_styles = store.setting("custom_styles", []) or []
    styles = list(custom_styles) + list(prompts.styles)
    whisper_models = [{"label": label, "value": val} for label, val in WHISPER_MODEL_PRESETS]
    return {
        "categories": categories,
        "styles": styles,
        "cover_styles": _cover_style_catalog()["cover_styles"],
        "common_ratios": ["9:16", "3:4", "16:9", "4:3"],
        "resolutions": ["1K", "2K"],
        "whisper_models": whisper_models,
        **_jianying_options(),
    }


@lru_cache(maxsize=128)
def _image_thumbnail(path, mtime_ns, size):
    from PIL import Image, ImageOps

    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source)
        image.thumbnail((288, 288), Image.Resampling.LANCZOS)
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, format="JPEG", quality=82)
        return buffer.getvalue()


@app.get("/api/media")
def api_media(request: Request, path: str = Query(..., description="Absolute local path to media file"),
              thumbnail: bool = False) -> Response:
    target = _managed_file(path, "projects", "lab", "uploads")
    if not target and (music := _shared_music_directory()):
        candidate = Path(path).resolve()
        if candidate.parent == music and candidate.suffix.lower() in BGM_EXTENSIONS and candidate.is_file():
            target = candidate
    if not target:
        raise HTTPException(status_code=404, detail="媒体文件不存在")
    media_type, _ = mimetypes.guess_type(str(target))
    if (not media_type or media_type == "image/svg+xml"
            or not media_type.startswith("image/" if thumbnail else ("image/", "audio/", "video/"))):
        raise HTTPException(status_code=404, detail="媒体文件格式不受支持")
    st = target.stat()
    variant = "-thumb" if thumbnail else ""
    etag = f'W/"{st.st_mtime_ns}-{st.st_size}{variant}"'
    cache_headers = {
        "X-Content-Type-Options": "nosniff",
        "ETag": etag,
        "Cache-Control": "private, max-age=3600, must-revalidate",
    }
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=cache_headers)
    if thumbnail:
        from PIL import Image

        try:
            image = _image_thumbnail(target, st.st_mtime_ns, st.st_size)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(status_code=404, detail="无法读取图片缩略图") from exc
        return Response(image, media_type="image/jpeg", headers=cache_headers)
    return FileResponse(path=str(target), media_type=media_type, headers=cache_headers)


# ─────────────────────────────────────────────────────────────────────────────
# Projects CRUD
# ─────────────────────────────────────────────────────────────────────────────


def _project_list_snapshot(pid, serialized):
    data = parse_project_snapshot(serialized)
    summary = {key: data[key] for key in (
        "title", "book_name", "category", "width", "height", "ratio", "updated", "source_url",
    ) if key in data}
    intake = data.get("intake_info")
    if isinstance(intake, dict):
        source_description = next((
            value.strip() for key in ("description", "text")
            if isinstance(value := intake.get(key), str) and value.strip()
        ), "")
        description = " ".join(source_description.split())
        summary["source_description_preview"] = description[:20] + ("…" if len(description) > 20 else "")
    project = None
    try:
        # The list never mutates a decoded snapshot.
        project = decode_project_snapshot(data, pid, copy_nested=False)
        issues = tuple(project_issues(project))
    except ProjectDataError as exc:
        issues = (str(exc),)
    except (TypeError, ValueError, AttributeError, KeyError):
        issues = ("项目数据格式异常",)
    return summary, project, issues


_cached_project_list_snapshot = lru_cache(maxsize=512)(_project_list_snapshot)


@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    costs = model_costs.CostSummaries(store)
    return {"projects": _project_list_rows(store.list_project_snapshots(), costs=costs), "cost": costs.overall()}


@app.get("/api/project-links")
def api_project_links() -> dict[str, Any]:
    return {"projects": store.project_links()}


@app.get("/api/projects/page")
def api_page_projects(
    page: int = Query(1, ge=1, le=1_000_000),
    page_size: int = Query(25, ge=1, le=100),
    q: str = Query("", max_length=200),
    include_preflight: bool = Query(True),
) -> dict[str, Any]:
    snapshots, current_page, total = store.page_project_snapshots(page, page_size, q.strip())
    costs = model_costs.CostSummaries(store)
    return {
        "projects": _project_list_rows(snapshots, include_preflight=include_preflight, costs=costs),
        "cost": costs.overall(),
        "page": current_page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }


def _project_list_rows(snapshots, *, include_preflight=True, costs=None):
    rows: list[dict[str, Any]] = []
    archived = store.archived_project_ids()
    copy_progress = store.copy_store.linked_project_progress([row["id"] for row in snapshots])
    resolved_progress = {}
    for entries in copy_progress.values():
        for entry in entries:
            document_id = entry["id"]
            if document_id not in resolved_progress:
                resolved_progress[document_id], _ = resolve_copy_progress(store, tasks, document_id, entry["progress"])
            entry["progress"] = resolved_progress[document_id]
    cached_file_exists = cache(_file_exists)
    model_input = cache(bridge.material_model_input)
    cached_style_input = cache(bridge.material_style_input)

    def file_exists(path):
        return bool(path) and cached_file_exists(str(path))

    def style_input(style_id):
        lookup = cached_style_input if isinstance(style_id, str) else bridge.material_style_input
        return lookup(style_id)

    def material_inputs(project):
        return bridge.material_inputs(project, model=model_input, style=style_input)

    validate_export = partial(validate_draft_project, file_exists=file_exists,
                              picture_issue=cache(draft_picture_issue), duration_of=cache(audio_duration))
    for r in snapshots:
        data = {}
        shots = []
        thumbnail_url = ""
        try:
            serialized = r["data"]
            # Cache only small snapshots and keep all settings and disk checks request-local.
            read_snapshot = (_cached_project_list_snapshot
                             if isinstance(serialized, str) and len(serialized) <= 32_768
                             else _project_list_snapshot)
            data, project, issues = read_snapshot(r["id"], serialized)
            if project is not None:
                shots = project.shots
                thumbnail_url = _project_cover_thumbnail(project, r["cover_json"])
            blockers = list(issues) if issues else None
            if blockers is None and include_preflight:
                blockers = _draft_blockers(project, r, file_exists, material_inputs, validate_export)
        except ProjectDataError as exc:
            blockers = [str(exc)]
        except (TypeError, ValueError, AttributeError, KeyError):
            blockers = ["项目数据格式异常"]
        img_done = sum(1 for shot in shots if file_exists(shot.image))
        audio_done = sum(1 for shot in shots if file_exists(shot.audio))
        w, h, invalid_canvas = _canvas_dimensions(data)
        ratio_val = str(data.get("ratio") or ("16:9" if w > h else "9:16"))
        title_val = str(data.get("title") or r["title"] or "未命名作品")
        upd_val = str(r["updated"] or data.get("updated") or "")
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
                "cover_thumbnail_url": thumbnail_url,
                "archived": r["id"] in archived,
                "book_recreation": copy_progress.get(r["id"], []),
                "cost": costs.project(r["id"]) if costs else None,
                "updated": upd_val,
                "updated_at": upd_val,
                "source_url": str(data.get("source_url") or ""),
                "source_description_preview": data.get("source_description_preview", ""),
                "video_url": str(data.get("source_url") or ""),
                "data_warning": "画布数据有误，请打开项目检查" if invalid_canvas else "",
                "export_blockers": blockers,
            }
        )
    return rows


@app.get("/api/costs/projects/{pid}")
def api_project_cost(pid: str):
    return _project_cost(_load_project_or_404(pid))


def _project_cover_thumbnail(project, saved_cover):
    try:
        state = _normalize_cover_state(project, json.loads(saved_cover) if saved_cover else {})
    except (ValueError, TypeError):
        state = _normalize_cover_state(project, {})
    active = _find_cover(state["history"], state["active"])
    info = project.intake_info if isinstance(project.intake_info, dict) else {}
    folder = store.project_dir(project).resolve()
    legacy = folder / "cover" / "cover.png"
    candidates = ((active["path"] if active else "", "cover"), (str(legacy), "cover"),
                  (info.get("cover_local_path"), "source"))
    for raw, directory in candidates:
        if isinstance(raw, str) and raw and (path := _managed_file(raw, "projects")) and path.is_relative_to(folder / directory):
            try:
                return f"{_media_url_for(path)}&v={path.stat().st_mtime_ns}&thumbnail=true"
            except OSError:
                continue
    return ""


def _draft_bgm_issues(project: Project, *, file_exists=_file_exists) -> tuple[bool, bool]:
    custom = project.bgm_mode == "custom"
    music_enabled = project.bgm_mode == "auto_reference" or (custom and bool(project.bgm))
    return custom and not file_exists(project.bgm), music_enabled and project.bgm_volume == 0


def _require_storyboard(project: Project, *, stale_message: str = "文案已修改，请先重新分镜") -> None:
    if warnings := getattr(project, "_structure_warnings", ()):
        raise ProjectDataError("；".join(warnings))
    require_current_storyboard(project)
    if project.storyboard_text_hash and project.storyboard_text_hash != digest(project.working_text):
        raise ValueError(stale_message)


def _draft_blockers(project, row, file_exists, material_inputs, validate_export):
    if not project.shots:
        return ["没有分镜"]
    blockers = []
    try:
        _require_storyboard(project, stale_message="文案已修改，请更新分镜")
    except ValueError as exc:
        blockers.append(str(exc))
    if bridge.stale_materials(project, get_inputs=material_inputs):
        blockers.append("素材需要确认")
    for index, shot in enumerate(project.shots, start=1):
        missing = [label for attr, label in (("image", "图片"), ("audio", "配音")) if not file_exists(getattr(shot, attr))]
        if not shot.subtitles:
            missing.append("字幕")
        if missing:
            blockers.append(f"第 {index} 镜缺少{'、'.join(missing)}")
    missing_bgm, zero_gain = _draft_bgm_issues(project, file_exists=file_exists)
    if missing_bgm:
        blockers.append("背景音乐文件丢失")
    if zero_gain:
        blockers.append("背景音乐增益为 0")
    try:
        saved_cover = json.loads(row["cover_json"]) if row["cover_json"] is not None else {}
        cover = (_selected_cover(project, _normalize_cover_state(project, saved_cover))
                 if isinstance(saved_cover, dict) and saved_cover.get("first_frame") else None)
        if not blockers:
            playlist = json.loads(row["playlist_json"]) if project.bgm_mode == "custom" and row["playlist_json"] else []
            _validate_draft_supplements(project, cover, playlist)
            export_project = _prepare_export_project(project)
            if len(playlist) > 1:
                # All inputs have passed decoding. Export replaces the old selection with their compiled track.
                export_project.bgm = playlist[0]
            validate_export(export_project)
    except (OSError, ValueError) as exc:
        blockers.append(str(exc))
    return blockers


ALLOWED_PROJECT_FIELDS = {
    "title",
    "book_name",
    "book_author",
    "parent_project_id",
    "source_url",
    "intake_info",
    "video_description",
    "video_tags",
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
    "timeline_speed",
    "split_mode",
    "storyboard_shot_min_chars",
    "storyboard_shot_max_chars",
    "original_text",
    "working_text",
    "voice_script",
    "pronunciation_map",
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
    "subtitle_intro",
    "subtitle_outro",
    "subtitle_loop",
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

_PROJECT_FIELD_ALIASES = {
    "title": ("name",),
    "source_url": ("video_url",),
    "original_text": ("source_text",),
    "working_text": ("draft_text",),
    "ratio": ("aspect_ratio",),
    "intake_info": ("intake",),
    "person_name_enabled": ("show_person_name",),
    "disclaimer_enabled": ("show_disclaimer",),
    "style_id": ("art_style",),
    "category": ("track",),
    "image_profile_id": ("image_model",),
    "tts_profile_id": ("audio_model",),
    "voice_id": ("voice",),
    "speed": ("speech_speed", "speech_rate"),
}
_PROJECT_INPUT_ONLY_ALIAS_FIELDS = {"category", "voice_id"}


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


def _resolve_alias_value(
    payload: dict[str, Any], alias_keys: str | tuple[str, ...], canon_key: str, current_val: Any
) -> tuple[bool, Any]:
    canonical = payload.get(canon_key)
    if canonical is not None and canonical != current_val:
        return True, canonical
    keys = (alias_keys,) if isinstance(alias_keys, str) else alias_keys
    fallback = canonical
    for key in reversed(keys):
        value = payload.get(key)
        if value is None:
            continue
        if value != current_val:
            return True, value
        if fallback is None:
            fallback = value
    return fallback is not None, fallback


def _normalize_shot_dict(item: dict[str, Any], existing: Shot | None = None) -> dict[str, Any]:
    data = dict(item)
    if existing is not None:
        data.setdefault("timeline_speed", existing.timeline_speed)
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
    shot_range_keys = ("storyboard_shot_min_chars", "storyboard_shot_max_chars")
    if any(key in normalized for key in shot_range_keys):
        minimum, maximum = (normalized.get(key, getattr(p, key)) for key in shot_range_keys)
        if type(minimum) is not int or type(maximum) is not int or (
            (minimum, maximum) != (0, 0) and not (15 <= minimum <= 180 and 20 <= maximum <= 200 and minimum <= maximum)
        ):
            raise HTTPException(status_code=400, detail="自定义单镜范围须为最少 15～180 字、最多 20～200 字，且最少不大于最多")

    # Resolve bi-directional field aliases
    for canon_key, aliases in _PROJECT_FIELD_ALIASES.items():
        cur = getattr(p, canon_key, None)
        found, val = _resolve_alias_value(payload, aliases, canon_key, cur)
        if found:
            normalized[canon_key] = val

    for field in ("width", "height", "fps"):
        if field in normalized:
            try:
                normalized[field] = _positive_int(normalized[field])
            except (TypeError, ValueError, OverflowError) as exc:
                raise HTTPException(status_code=400, detail=f"{field} 必须为正整数") from exc
    for field in ("title", "book_name", "book_author", "parent_project_id", "source_url", "original_text", "working_text", "voice_script", "video_description",
                  "image_profile_id", "tts_profile_id", "voice_id", "ratio", "resolution"):
        if field in normalized and not isinstance(normalized[field], str):
            raise HTTPException(status_code=400, detail=f"{field} 必须为文本")
    if "shots" in normalized and (not isinstance(normalized["shots"], list)
                                  or any(not isinstance(item, dict) for item in normalized["shots"])):
        raise HTTPException(status_code=400, detail="分镜必须为对象列表")
    if "pronunciation_map" in normalized:
        normalized["pronunciation_map"] = normalize_pronunciation_map(normalized["pronunciation_map"])
    if "video_tags" in normalized:
        if not isinstance(normalized["video_tags"], list):
            raise HTTPException(status_code=400, detail="话题标签必须为列表")
        normalized["video_tags"] = book_recreation.normalize_video_tags(normalized["video_tags"])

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
    old_working_text = p.working_text
    old_voice_script = p.voice_script
    if "title" in normalized and normalized["title"] != p.title:
        p.auto_title = False
    if had_shots and not p.storyboard_text_hash and p.working_text != normalized.get("working_text", p.working_text):
        p.storyboard_text_hash = digest(p.working_text)
    new_working_text = normalized.get("working_text", old_working_text)
    working_text_changed = new_working_text != old_working_text
    voice_script_explicitly_changed = (
        "voice_script" in normalized and normalized["voice_script"] != old_voice_script
    )
    if working_text_changed and not voice_script_explicitly_changed:
        normalized["voice_script"] = ""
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


def _project_llm_models(project: Project) -> dict[str, str]:
    return store.setting("studio_llm_models:" + project.id, {})


def _archive_root_setting(value):
    if isinstance(value, str) and not value.strip():
        return ""
    try:
        return str(absolute_directory(value))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _prepare_project_archive(project, payload):
    if "archive_root" not in payload:
        return
    value = _archive_root_setting(payload["archive_root"])
    if value != store.setting("studio_archive_root:" + project.id, ""):
        pending = getattr(project, "_pending_studio_settings", {})
        project._pending_studio_settings = {
            **pending,
            "studio_archive_root": value,
            "studio_archive_path": "",
            "studio_archive_dir": "",
        }


def _prepare_visual_assets(project, payload):
    if "visual_assets" not in payload:
        return
    raw = payload["visual_assets"]
    if not isinstance(raw, dict):
        raise HTTPException(status_code=400, detail="剪映素材选择无效")
    saved = store.setting("studio_visual_assets:" + project.id, {})
    choices = asset_choices(store.setting("asset_library_root", ""))
    selected = {kind: raw.get(kind, "") for kind in ("effect", "animation", "filter", "transition")}
    for kind, value in selected.items():
        if value and value != saved.get(kind) and not any(item["value"] == value for item in choices.get(kind, [])):
            raise HTTPException(status_code=400, detail="该剪映素材不在已支持的素材库中")
    if selected != saved and (saved or any(selected.values())):
        pending = getattr(project, "_pending_studio_settings", {})
        project._pending_studio_settings = {**pending, "studio_visual_assets": selected}


def _prepare_project_llm(project: Project, payload: dict[str, Any]) -> None:
    if "llm_profile_id" in payload or "llm_model" in payload:
        value = None
        if "llm_profile_id" not in payload or payload["llm_profile_id"] is not None:
            _, value = _resolve_alias_value(payload, "llm_model", "llm_profile_id", store.project_llm_spec(project.id))
        project._pending_llm_model = str(value or "").strip()
    if "llm_models" not in payload:
        return
    incoming = payload["llm_models"]
    if not isinstance(incoming, dict) or any(role not in LLM_ROLES for role in incoming):
        raise HTTPException(status_code=400, detail="文本模型用途无效")
    saved = _project_llm_models(project)
    models = dict(saved)
    for role, value in incoming.items():
        if not isinstance(value, str):
            raise HTTPException(status_code=400, detail="文本模型选择无效")
        selected = value.strip()
        if selected and selected != saved.get(role):
            try:
                bridge.resolve_model("llm", selected)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        models[role] = selected
    if models != saved:
        project._pending_studio_settings = {**getattr(project, "_pending_studio_settings", {}), "studio_llm_models": models}


def _prepare_book_recreation(project, payload):
    if "book_recreation_brief" in payload:
        try:
            brief = book_recreation.normalize_brief(payload["book_recreation_brief"])
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        project._pending_studio_settings = {
            **getattr(project, "_pending_studio_settings", {}), "studio_book_recreation": brief,
        }


def _ensure_dated_project_dir(project) -> str:
    if copy_library.is_copy_document(project.id):
        return ""
    existing = str(store.setting(f"studio_archive_dir:{project.id}", "") or "").strip()
    title = str(getattr(project, "title", "") or "").strip()
    if not existing and (not title or title in ("未命名项目", "未命名作品")):
        return ""
    custom_root = str(store.setting(f"studio_archive_root:{project.id}", "") or "").strip()
    root = Path(custom_root) if custom_root else Path(store.setting("archive_root", "") or _default_archive_root())
    created_dir = sync_project_archive_directory(
        root,
        project.title,
        created_at=getattr(project, "created", ""),
        project_id=project.id,
        existing_dir=existing,
    )
    resolved = str(created_dir)
    cur_arch_path = str(store.setting(f"studio_archive_path:{project.id}", "") or "").strip()
    if resolved != existing:
        store.set_setting(f"studio_archive_dir:{project.id}", resolved)
        if existing and cur_arch_path:
            try:
                rel = Path(cur_arch_path).relative_to(Path(existing))
                cur_arch_path = str(Path(resolved) / rel) if str(rel) != "." else resolved
                store.set_setting(f"studio_archive_path:{project.id}", cur_arch_path)
            except ValueError:
                pass
    if not custom_root and cur_arch_path:
        synced_materials_path = sync_materials_archive_directory(project.title, project.id, cur_arch_path)
        if synced_materials_path != cur_arch_path:
            store.set_setting(f"studio_archive_path:{project.id}", synced_materials_path)
    return resolved


@app.post("/api/projects")
def api_create_project(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    p = Project()
    if payload:
        _apply_project_updates(p, payload)
    _prepare_project_llm(p, payload)
    _prepare_project_archive(p, payload)
    _prepare_visual_assets(p, payload)
    _prepare_book_recreation(p, payload)
    if "disclaimer_opacity" in payload:
        p._pending_studio_settings = {**getattr(p, "_pending_studio_settings", {}),
                                      "studio_disclaimer_opacity": _validated_disclaimer_opacity(payload["disclaimer_opacity"])}
    store.save(p)
    if p.title and p.title != "未命名项目":
        _ensure_dated_project_dir(p)
    return {"project": _project_payload(p)}


@app.get("/api/projects/{pid}")
def api_get_project(pid: str) -> dict[str, Any]:
    p = _load_project_or_404(pid, track_changes=False)
    return {"project": _project_payload(p)}


def _copy_document_or_404(document_id):
    if not copy_library.is_copy_document(document_id):
        raise HTTPException(status_code=404, detail="文案不存在")
    return _load_project_or_404(document_id)


def _production_project_or_404(project_id):
    if copy_library.is_copy_document(project_id):
        raise HTTPException(status_code=404, detail="请选择制作项目")
    return _load_project_or_404(project_id)


def _copy_versions(document_id):
    return store.setting(f"{copy_library.VERSIONS}:{document_id}", [])


@app.post("/api/projects/import-copy")
def api_import_project_copy(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    value = str(payload.get("project_path") or "").strip().strip('"')
    if not value:
        raise HTTPException(status_code=400, detail="请填写旧项目目录")
    try:
        project = import_project_copy(store, Path(value))
    except sqlite3.Error as exc:
        bridge.logger.exception("Could not commit imported project")
        raise HTTPException(status_code=503, detail="副本未能登记，请稍后重试") from exc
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
    _prepare_project_archive(p, payload)
    _prepare_visual_assets(p, payload)
    _prepare_book_recreation(p, payload)
    if "disclaimer_opacity" in payload:
        p._pending_studio_settings = {**getattr(p, "_pending_studio_settings", {}),
                                      "studio_disclaimer_opacity": _validated_disclaimer_opacity(payload["disclaimer_opacity"])}
    if getattr(p, "_structure_warnings", []):
        if payload.get("confirm_structure_repair") is not True or "shots" not in payload:
            raise ProjectDataError("分镜结构已损坏，请确认保留可读镜头并备份原数据")
        atomic_json(store.project_dir(p) / f"project.recovery-{uid()}.json", p._raw_repair_source)
        p._structure_warnings = []
    p.touch()
    store.save(p)
    _ensure_dated_project_dir(p)
    return {"project": _project_payload(p)}


@app.delete("/api/projects/{pid}")
def api_delete_project(pid: str) -> dict[str, Any]:
    _load_project_or_404(pid)
    if tasks.project_busy(pid) or tasks.queue.active_plan(pid):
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
        "content": "统一回复下：视频同款📖《{book_name}》放在橱窗里了。点击我的头像 → 进入主页 → 点【商品橱窗】就能看到，需要的家人自取。",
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
        "content": "走过千山万水，最终都要回到书卷里。大家常问的那些历史地理经典，我都整理在橱窗里了，点击我的头像进入主页 → 点【商品橱窗】就能看到。[爱心][玫瑰]",
    },
    {
        "id": "guide_general_next_ep",
        "category": "series_live",
        "name": "下集已更新 · 点击头像置顶引导（通用·无书名）",
        "content": "下集已更新，点击我的头像进入主页，在置顶或最新视频里就能接着看❤️❤️\n更多同系列作品，进主页都能看到。",
    },
    {
        "id": "guide_next_ep_with_book",
        "category": "series_live",
        "name": "下集已更新 · 点击头像并引流橱窗（含书名）",
        "content": "这期没讲完，下集已更新！点击我的头像进入主页就能接着看；想带回原著《{book_name}》的朋友，主页【商品橱窗】也有。",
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
    {
        "id": "preset_lijinhei",
        "name": "俪金黑（黄字黑描边 · 无底框）",
        "description": "剪映「俪金黑」16号亮黄字 + 40 宽度黑色描边 + 无底框 + 中下方 (-0.42)",
        "subtitle_preset": "legacy",
        "subtitle_font": "俪金黑",
        "subtitle_size": 16.0,
        "subtitle_y": -0.42,
        "subtitle_color": "#FFDE00",
        "subtitle_bold": False,
        "subtitle_border_width": 40.0,
        "subtitle_background": False,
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


def _all_default_comment_templates() -> list[dict[str, str]]:
    existing_ids = {t["id"] for t in ENHANCED_COMMENT_TEMPLATES}
    base = [{**t, "category": t.get("category") or "showcase_no_cart"} for t in ENHANCED_COMMENT_TEMPLATES]
    return base + [dict(t) for t in DEFAULT_COMMENT_TEMPLATES if t["id"] not in existing_ids]


def _load_all_comment_templates() -> list[dict[str, str]]:
    return store.comment_templates(_all_default_comment_templates())


def _comment_template_fields(item: dict[str, Any]) -> dict[str, str]:
    out = {key: str(item.get(key) or "").strip() for key in ("name", "content")}
    cat = str(item.get("category") or "").strip()
    if cat:
        out["category"] = cat
    return out


def _render_comment_guide_enhanced(
    content: str,
    *,
    book_name: str = "",
    title: str = "",
    person_name: str = "",
    author: str = "",
    edition: str = "",
    episode_title: str = "",
) -> str:
    b = (book_name or "").strip()
    b_dot = "·".join(list(b)) if b else ""
    b_dash = "-".join(list(b)) if b else ""
    txt = str(content or "")
    txt = (
        txt.replace("{book_name_dot}", b_dot)
        .replace("{book_name_dash}", b_dash)
        .replace("{author}", (author or "").strip())
        .replace("{edition}", (edition or "").strip())
        .replace("{episode_title}", (episode_title or "").strip())
    )
    return render_comment_guide(txt, book_name=b, title=title, person_name=person_name)


def _normalize_jianying_preset(item: dict[str, Any], *, legacy: bool = False) -> dict[str, Any]:
    preset = copy.deepcopy(item)
    dynamics = preset.get("dynamics_template")
    if dynamics is not None:
        try:
            preset["dynamics_template"] = _sanitize_dynamics_template(dynamics)
        except ValueError:
            if not legacy:
                raise
            preset["dynamics_template"] = normalize_dynamics({"animation": ["缩放"], "motion": [], "strength": 1.0})
    return preset


def _load_jianying_presets() -> list[dict[str, Any]]:
    saved = store.setting("jianying_presets", None)
    deleted_ids = {str(x) for x in (store.setting("deleted_jianying_preset_ids", []) or []) if x}
    if isinstance(saved, list):
        existing_ids = {str(item.get("id") or "") for item in saved if isinstance(item, dict)}
        items = list(saved) + [
            p for p in DEFAULT_JIANYING_PRESETS if p["id"] not in existing_ids and p["id"] not in deleted_ids
        ]
    else:
        items = [p for p in DEFAULT_JIANYING_PRESETS if p["id"] not in deleted_ids]
    return [_normalize_jianying_preset(item, legacy=True) for item in items if isinstance(item, dict)]


LLM_ROLES = ("copy", "recreation_review", "recreation_write", "routine", "storyboard", "calibration")
COPY_REWRITE_ROUND_ROLES = ("copy_rewrite_r1", "copy_rewrite_r2", "copy_rewrite_r3", "copy_rewrite_r4")


def _wenpp_state_for_project(project: Project, saved=None) -> dict[str, Any]:
    if saved is None:
        saved = store.setting(f"studio_wenpp_check:{project.id}", {})
    if not isinstance(saved, dict) or not saved:
        return {}
    source_text = project.original_text.strip()
    current_text = _copy_text_for_review(project)
    stale = (not source_text or not current_text
             or saved.get("source_sha256") != hashlib.sha256(source_text.encode("utf-8")).hexdigest()
             or saved.get("copy_sha256") != hashlib.sha256(current_text.encode("utf-8")).hexdigest())
    ev_path = str(saved.get("evidence_path") or "")
    return {
        **saved,
        "stale": stale,
        "evidence_url": _media_url_for(ev_path) if ev_path and Path(ev_path).is_file() else "",
    }


def _copy_strict_wenpp_gate_enabled(settings=None) -> bool:
    value = store.setting("copy_strict_wenpp_gate", "") if settings is None else settings.get("copy_strict_wenpp_gate", "")
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _wenpp_passed(report: dict[str, Any]) -> bool:
    return report.get("status") == "completed" and report.get("stale") is False and report.get("passed") is True


def _configured_copy_rewrite_rounds(settings=None) -> int:
    saved = store.setting("copy_rewrite_rounds", "3") if settings is None else settings.get("copy_rewrite_rounds", "3")
    raw = str(saved or "3").strip()
    return 4 if raw == "4" else 3


def _resolve_rewrite_round_profiles(
    proj: Project | None,
    round_count: int = 3,
    override_models: list[str] | None = None,
) -> list[dict[str, Any]]:
    count = 4 if int(round_count or 3) == 4 else 3
    overrides = override_models if isinstance(override_models, list) else []
    profiles: list[dict[str, Any]] = []
    for idx in range(count):
        role_key = COPY_REWRITE_ROUND_ROLES[idx]
        override = str(overrides[idx] or "").strip() if idx < len(overrides) else ""
        if override:
            profiles.append(_get_project_llm_profile(proj, override, role="copy"))
            continue
        provider = str(store.setting(f"{role_key}_llm_provider_id", "") or "").strip()
        model = str(store.setting(f"{role_key}_llm_model", "") or "").strip()
        if provider and model:
            profiles.append(bridge.resolve_model("llm", f"{provider}::{model}"))
        else:
            profiles.append(_get_project_llm_profile(proj, role="copy"))
    return profiles


def _get_project_llm_profile(
    proj: Project | None = None, override_spec: str = "", *, role: str = "copy"
) -> dict[str, Any]:
    project_models = _project_llm_models(proj) if proj else {}
    selected = project_models.get(role, "")
    legacy = store.project_llm_spec(proj.id) if proj and role not in project_models else ""
    provider = store.setting(f"{role}_llm_provider_id", "")
    model = store.setting(f"{role}_llm_model", "")
    configured = f"{provider}::{model}" if provider and model else ""
    return bridge.resolve_model("llm", str(override_spec or selected or configured or legacy or "").strip())


def _recreation_stage_profile(proj: Project, role: str, copy_cfg: dict[str, Any]) -> dict[str, Any]:
    """Use explicit per-doc copy override first, else role setting, else copy_cfg."""
    if _project_llm_models(proj).get("copy"):
        return copy_cfg
    provider = str(store.setting(f"{role}_llm_provider_id", "") or "").strip()
    model = str(store.setting(f"{role}_llm_model", "") or "").strip()
    if provider and model:
        return bridge.resolve_model("llm", f"{provider}::{model}")
    return copy_cfg


def _get_routine_llm_profile(proj: Project | None = None) -> dict[str, Any]:
    """Resolve light routine task LLM: routine -> recreation_review -> copy -> system default."""
    for role in ("routine", "recreation_review", "copy"):
        provider = str(store.setting(f"{role}_llm_provider_id", "") or "").strip()
        model = str(store.setting(f"{role}_llm_model", "") or "").strip()
        if provider and model:
            try:
                return bridge.resolve_model("llm", f"{provider}::{model}")
            except ValueError:
                pass
    return _get_project_llm_profile(proj, role="copy")


def _subtitle_llm_profile(profile_id="", model="", project=None):
    if profile_id or "::" in model:
        return _subtitle_calibration_profile(profile_id, model)
    if model and project is None:
        return _subtitle_calibration_profile("", model)
    profile = _get_project_llm_profile(project, role="calibration")
    if model:
        return _get_project_llm_profile(project, f"{profile['id']}::{model}", role="calibration")
    return profile


def _cover_history(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    history = []
    for item in value:
        if not isinstance(item, dict) or not all(isinstance(item.get(key), str) and item[key] for key in ("id", "path")):
            continue
        if "config" in item and not isinstance(item["config"], dict):
            item = {**item, "config": {}}
        history.append(item)
    return history


def _find_cover(history: list[dict[str, Any]], cover_id: Any) -> dict[str, Any] | None:
    return next((item for item in history if item["id"] == cover_id), None)


def _cover_state(project):
    saved = store.setting("studio_cover:" + project.id, {})
    return _normalize_cover_state(project, saved)


def _normalize_cover_state(project, saved):
    state = {"history": [], "active": "", "first_frame": False}
    if isinstance(saved, dict):
        state.update(saved)
        state["history"] = _cover_history(state["history"])
    legacy = store.root / "projects" / project.id / "cover" / "cover.png"
    if not state["history"] and legacy.is_file():
        state.update(active="legacy", history=[{"id": "legacy", "path": str(legacy), "config": {"main_title": project.cover_title}}])
    return state


def _selected_cover(project, state=None):
    if state is None:
        state = _cover_state(project)
    if not state.get("first_frame"):
        return None
    active = _find_cover(state["history"], state["active"])
    if not active:
        return None
    cover_dir = store.project_dir(project).resolve() / "cover"
    if str(getattr(project, "ratio", "") or "").strip() == "3:4":
        path_3x4 = _managed_file(active.get("path_3x4"), "projects") if active.get("path_3x4") else None
        if path_3x4 and path_3x4.is_relative_to(cover_dir):
            return path_3x4
        base_path = _managed_file(active.get("path"), "projects")
        if base_path and base_path.is_relative_to(cover_dir):
            dest_3x4 = base_path.with_name(f"{base_path.stem}-3x4.png")
            return crop_cover_to_3x4(base_path, dest_3x4)
    path = _managed_file(active["path"], "projects")
    if path and path.is_relative_to(cover_dir):
        return path
    raise ValueError("选作首帧的封面已丢失，请重新选择或关闭首帧")


def _prepare_export_project(project):
    return replace(
        project,
        bgm=project.bgm if project.bgm_mode == "custom" else "",
        dynamics_template=(_sanitize_dynamics_template(project.dynamics_template)
                           if project.dynamics_template is not None else None),
    )


def _validate_draft_supplements(project, cover, playlist):
    from PIL import Image

    if cover:
        try:
            with Image.open(cover) as image:
                image.load()
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            raise ValueError("选作首帧的封面无法读取，请重新选择或关闭首帧") from exc
    for track in playlist:
        path = _project_music_file(project, track)
        if not path:
            raise ValueError("配乐列表含不可用音频，请重新选择")
        try:
            if audio_duration(path) <= 0:
                raise ValueError("空音频")
        except (OSError, ValueError, RuntimeError) as exc:
            raise ValueError("配乐列表含无法解码的音频，请重新选择") from exc


def _studio_draft_inputs(project, cover_state, *, disclaimer_opacity=None) -> tuple[Path | None, str]:
    cover = _selected_cover(project, cover_state)
    baseline = draft_content_hash(project)
    if project.title_template_version >= 1 and project.disclaimer_enabled and project.disclaimer_text.strip():
        opacity = _disclaimer_opacity(project) if disclaimer_opacity is None else disclaimer_opacity
        baseline = digest([baseline, {"disclaimer_text_opacity": opacity}])
    playlist = _music_playlist(project) if project.bgm_mode == "custom" else []
    visual = store.setting("studio_visual_assets:" + project.id, {})
    if any(visual.values()):
        baseline = digest([baseline, visual])
    if playlist:
        baseline = digest([baseline, [(path, Path(path).stat().st_mtime_ns if _file_exists(path) else None) for path in playlist]])
    info = cover.stat() if cover else None
    return cover, digest([baseline, str(cover), info.st_size, info.st_mtime_ns]) if info else baseline


def _draft_media_hash(project, cover, playlist):
    paths = {path for shot in project.shots for path in (shot.image, shot.audio) if path}
    if cover:
        paths.add(str(cover))
    if len(playlist) > 1:
        paths.update(playlist)
    else:
        bgm = resolve_project_bgm(project)
        if bgm:
            paths.add(str(bgm))
    try:
        return digest({path: media_file_digest(path) for path in sorted(paths)})
    except OSError:
        # The export validator reports which source cannot be read.
        return None


def _sanitize_shot_subtitles(
    cues: list[dict[str, Any]],
    duration_us: int = 0,
    fps: int = 30,
) -> list[dict[str, Any]]:
    """Drop 60ms duplicate alignment artifacts and ensure every cue survives line wrapping at >= 1 frame."""
    if not isinstance(cues, list) or not cues:
        return []
    frame_us = max(34_000, int(round(1_000_000 / max(1, int(fps or 30)))) + 6_000)
    cleaned: list[dict[str, Any]] = []
    for raw in cues:
        if not isinstance(raw, dict):
            continue
        text = str(raw.get("text") or "").strip()
        if not text:
            continue
        st = max(0, int(raw.get("start_us") or 0))
        ed = int(raw.get("end_us") or 0)
        if duration_us > 0:
            ed = min(int(duration_us), ed)
        if ed <= st:
            continue
        cleaned.append({**raw, "text": text, "start_us": st, "end_us": ed})
    if not cleaned:
        return []

    normal_texts = {c["text"] for c in cleaned if (c["end_us"] - c["start_us"]) >= 150_000}
    filtered: list[dict[str, Any]] = []
    idx = 0
    while idx < len(cleaned):
        c = cleaned[idx]
        dur = c["end_us"] - c["start_us"]
        # Detect burst of <=90ms micro-fragments or micro-fragment duplicating a normal cue
        if dur <= 90_000:
            run_end = idx + 1
            while run_end < len(cleaned) and (cleaned[run_end]["end_us"] - cleaned[run_end]["start_us"]) <= 90_000:
                run_end += 1
            if (run_end - idx) >= 2 or c["text"] in normal_texts:
                idx = run_end if (run_end - idx) >= 2 else idx + 1
                continue
        if filtered and filtered[-1]["text"] == c["text"] and c["start_us"] <= filtered[-1]["end_us"] + 1_500_000:
            filtered[-1] = {**filtered[-1], "end_us": max(filtered[-1]["end_us"], c["end_us"])}
        else:
            filtered.append(c)
        idx += 1

    # Ensure every remaining cue has enough duration for line wrapping (>= 1 frame per wrapped line)
    result: list[dict[str, Any]] = []
    for i, c in enumerate(filtered):
        est_lines = max(1, (len(c["text"]) + 11) // 12)
        min_safe = est_lines * frame_us
        dur = c["end_us"] - c["start_us"]
        if dur < min_safe:
            next_st = filtered[i + 1]["start_us"] if i + 1 < len(filtered) else (duration_us if duration_us > 0 else c["end_us"] + min_safe)
            max_ed = max(c["end_us"], next_st)
            if max_ed - c["start_us"] >= min_safe:
                c = {**c, "end_us": c["start_us"] + min_safe}
            elif result:
                prev = result[-1]
                result[-1] = {**prev, "text": prev["text"] + c["text"], "end_us": max(prev["end_us"], c["end_us"])}
                continue
            elif i + 1 < len(filtered):
                filtered[i + 1] = {**filtered[i + 1], "text": c["text"] + filtered[i + 1]["text"], "start_us": min(c["start_us"], filtered[i + 1]["start_us"])}
                continue
        result.append(c)
    return result


def _enrich_alignment_plan(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, row in enumerate(plan or []):
        if not isinstance(row, dict):
            continue
        st_us = int(row.get("start_us") or 0)
        ed_us = int(row.get("end_us") or 0)
        dur_us = int(row.get("duration_us") or max(0, ed_us - st_us))
        sanitized_cues = _sanitize_shot_subtitles(row.get("cues") or [], dur_us) if isinstance(row.get("cues"), list) else row.get("cues")
        matched = str(row.get("matched_text") or row.get("subtitle_text") or row.get("text") or "").strip()
        if isinstance(sanitized_cues, list) and sanitized_cues:
            matched = " ".join(str(c.get("text") or "").strip() for c in sanitized_cues if isinstance(c, dict)).strip()
        shot_txt = str(row.get("shot_text") or row.get("narration") or "").strip()
        confidence = _subtitle_match_ratio(shot_txt, matched)
        idx = int(row.get("index") if row.get("index") is not None else i)
        out.append(
            {
                **row,
                "cues": sanitized_cues if isinstance(sanitized_cues, list) else row.get("cues"),
                "matched_text": matched,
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
        current = bridge.active_task.get()
        aid = store.attempt("llm", f"{current['project_id']}/intake-ocr",
                            {"model": cfg["model"], "image_hash": digest(b64)}, cfg["id"]) if current else None
        try:
            data = await _limited("text", api.request, "POST", "chat/completions", json=body)
        except Exception as exc:
            if aid:
                api.record_error(aid, exc)
            raise
        if aid:
            store.update_attempt(aid, "succeeded", usage=data.get("usage"), request_id=data.get("id"))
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
    compact = re.sub(
        r"[^\S\n]*\n+[^\S\n]*",
        lambda match: " " if (
            re.fullmatch(r"[A-Za-z0-9]", raw[match.start() - 1:match.start()])
            and re.fullmatch(r"[A-Za-z0-9]", raw[match.end():match.end() + 1])
        ) else "",
        raw,
    )
    # Split by sentence-ending punctuation
    sentences = [s for s in re.split(r"(?<=[。！？!?])", compact) if s.strip()]
    if len(sentences) <= 1:
        # No sentence punctuation: split by commas or fixed char window
        clauses = [c for c in re.split(r"(?<=[，,；;])", compact) if c.strip()]
        if len(clauses) <= 1:
            sentences = re.findall(r"[A-Za-z0-9]+(?:[.'’_\-][A-Za-z0-9]+)*|\s+|.", compact)
        else:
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
    role: str = "copy",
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
        cfg = _get_project_llm_profile(proj, llm_model_spec, role=role)
        llm_api = API(store, cfg, token, lambda _m: None)
        out = (await _limited("text", llm_api.llm, PARAGRAPH_FORMAT_SYSTEM_PROMPT, raw, proj.id + "/paragraph")).strip()
        if out and _paragraph_content_preserved(raw, out):
            out_norm = "\n\n".join(p.strip() for p in re.split(r"\n\s*\n+", out.replace("\r\n", "\n")) if p.strip())
            if "\n\n" in out_norm or content_char_count(raw) < 100:
                return out_norm, True
    except Exception:
        pass
    return _rule_format_paragraphs(raw), False


def _paragraph_content_preserved(source: str, formatted: str) -> bool:
    word = r"[A-Za-z0-9]+(?:[.'’_\-][A-Za-z0-9]+)*"
    if re.findall(word, source) != re.findall(word, formatted):
        return False
    original = "".join(source.split())
    position = 0
    for char in "".join(formatted.split()):
        if position < len(original) and char == original[position]:
            position += 1
        elif char not in "。！？!?，,." or (
            0 < position < len(original)
            and original[position - 1].isdigit() and original[position].isdigit()
        ):
            return False
    return position == len(original)


def _share_links(text):
    return re.findall(r"https?://[^\s，。；）>、,;<>\"“”]+", text.strip(), re.IGNORECASE)


@app.post("/api/projects/batch-intake")
async def api_batch_project_intake(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    text = payload.get("links")
    if not isinstance(text, str) or len(text) > 100_000:
        raise HTTPException(status_code=400, detail="请粘贴视频分享链接")
    lines = [(number, line.strip()) for number, line in enumerate(text.splitlines(), 1) if line.strip()]
    if not 1 <= len(lines) <= 30:
        raise HTTPException(status_code=400, detail="一次可添加 1～30 个项目")
    rows = []
    for number, line in lines:
        row = {"line": number}
        rows.append(row)
        urls = _share_links(line)
        if len(urls) != 1:
            row["error"] = "每行请填写一个有效的视频链接"
            continue
        try:
            has_host = bool(urlsplit(urls[0]).hostname)
        except ValueError:
            has_host = False
        if not has_host:
            row["error"] = "视频链接无效"
            continue
        project = Project(title=f"待抓取项目（第 {number} 行）", auto_title=True, source_url=urls[0])
        try:
            await asyncio.to_thread(store.save, project)
            row["project_id"] = project.id
            task = await api_project_intake(project.id, {"step": "fetch", "cover_ocr": False})
            row.update(task_id=task["task_id"], status=task["status"])
        except bridge.TaskBusy:
            row["error"] = "项目已创建，队列暂满，请打开项目单独抓取"
        except (OSError, sqlite3.Error, ProjectDataError):
            _ops_logger.exception("Could not create batch intake project at line %s", number)
            row["error"] = "项目保存失败"
    return {"rows": rows}


@app.post("/api/projects/{pid}/intake")
async def api_project_intake(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    original_links = _share_links(p.source_url)
    urls = _share_links(str(payload.get("share_url") or payload.get("video_url") or p.source_url or ""))
    share_url = urls[0] if urls else ""
    allowed_sources = {original_links[0] if original_links else p.source_url.strip(), share_url}
    step_mode = str(payload.get("step") or "all").strip().lower()
    if step_mode not in ("all", "fetch", "asr", "calibrate"):
        step_mode = "all"
    force_fetch = bool(payload.get("force_fetch", False))
    if step_mode in ("all", "fetch", "asr") and not share_url:
        raise HTTPException(status_code=400, detail="请先输入有效的视频分享链接")
    default_asr = str(store.setting("default_asr_engine", "local_whisper") or "local_whisper").strip().lower()
    asr_engine = str(payload.get("asr_engine") or default_asr).strip().lower()
    if asr_engine not in ("local_whisper", "doubao", "bailian"):
        asr_engine = "local_whisper"
    asr_model = str(payload.get("asr_model") or "").strip()
    ai_calibrate = bool(payload.get("ai_calibrate", store.setting("intake_ai_calibrate", asr_engine == "local_whisper")))
    llm_model_spec = str(payload.get("llm_model") or "").strip()
    vision_model = str(payload.get("vision_model", store.setting("intake_vision_model", "")) or "").strip()

    def check_source(project):
        links = _share_links(project.source_url)
        if (links[0] if links else project.source_url.strip()) not in allowed_sources:
            raise ValueError("视频链接已更换，请对新链接重新抓取")

    async def work(token, update):
        proj = _load_project_or_404(pid)
        check_source(proj)
        proj_dir = store.project_dir(proj)
        src_dir = proj_dir / "source" / digest(share_url)[:24]
        src_dir.mkdir(parents=True, exist_ok=True)
        existing_info = dict(proj.intake_info) if isinstance(proj.intake_info, dict) else {}
        applied_refs = model_costs.clean_refs(existing_info.get("transcription_cost_attempts"))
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
                recognize_cover = payload.get("cover_ocr") is not False
                update("① 正在下载封面并识别封面主/副标题…" if recognize_cover else "① 正在下载视频封面…",
                       stage=0, percent=28)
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
                            if recognize_cover:
                                cm, cs, status = await _recognize_cover_titles_from_image(cover_file, token, vision_model)
                                info["cover_ocr_status"] = status
                                if cm:
                                    info["cover_main_title"] = cm
                                if cs:
                                    info["cover_sub_title"] = cs
                            else:
                                info["cover_ocr_status"] = "skipped"
                except bridge.Cancelled:
                    raise
                except Exception:
                    pass

            info_clean = {k: v for k, v in info.items() if k not in ("raw", "headers")}
            if applied_refs:
                info_clean["transcription_cost_attempts"] = applied_refs
            if existing_info.get("pending_transcript"):
                info_clean["pending_transcript"] = existing_info["pending_transcript"]
                info_clean["pending_transcription_cost_attempts"] = model_costs.clean_refs(
                    existing_info.get("pending_transcription_cost_attempts")
                )
            auto_cat_key, auto_cat_name = classify_video_category(
                info_clean.get("title", ""), info_clean.get("text", ""), info_clean.get("tags") or []
            )
            info_clean.update(auto_category=auto_cat_key, auto_category_name=auto_cat_name)
            atomic_json(src_dir / "video_info.json", info_clean)
            def apply_fetch(latest):
                check_source(latest)
                latest.source_url = share_url
                latest.intake_info = info_clean
                if latest.auto_title and info_clean.get("title"):
                    latest.title = str(info_clean["title"])[:40]

            proj = _save_scoped_result(pid, apply_fetch)
            if proj.title and proj.title not in ("未命名项目", "未命名作品"):
                _ensure_dated_project_dir(proj)
            allowed_sources.intersection_update({share_url})
            if step_mode == "fetch":
                update("视频基本信息已抓取" if payload.get("cover_ocr") is False else "视频信息与封面标题抓取完成",
                       stage=4, percent=100)
                return {"project": _project_payload(proj), "intake_info": info_clean}

        # ── STAGE 2: ASR Transcription (local_whisper, bailian, or doubao) ──
        transcript = str(existing_info.get("pending_transcript") or proj.original_text or "").strip()
        transcript_refs = model_costs.clean_refs(
            existing_info.get("pending_transcription_cost_attempts") if existing_info.get("pending_transcript") else applied_refs
        )
        used_engine = asr_engine
        used_model = asr_model
        if step_mode in ("all", "asr"):
            transcript_refs = []
            media_url_src = str(info.get("asr_url") or info.get("audio_url") or info.get("video_url") or "").strip()
            if not media_url_src:
                raise ValueError("尚无已抓取的视频直链，请先点击「仅抓取视频信息」")
            use_local_download = asr_engine == "local_whisper"
            if asr_engine == "bailian":
                bailian_cfg = get_bailian_asr_config(store)
                used_model = asr_model or bailian_cfg["model"]
                use_local_download = bailian_model_meta(used_model)["mode"] == "sync"

            if use_local_download:
                media_file = src_dir / "source_media.mp4"
                engine_label = f"百炼 ({used_model})" if asr_engine == "bailian" else "本地 GPU Whisper"
                if media_file.is_file() and media_file.stat().st_size > 10_000 and not force_fetch:
                    update(f"② 已命中本地缓存音轨，直接进入 {engine_label} 转写…", stage=1, percent=45)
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
                if asr_engine == "bailian":
                    update(f"③ 正在调用百炼语音识别 ({used_model}) 提取文案…", stage=2, percent=55)
                    asr_res = await _transcribe_local_audio(
                        pid + "/intake-asr",
                        media_file,
                        asr_engine="bailian",
                        asr_model=used_model,
                        language="zh",
                        token=token,
                        progress=lambda msg: update(f"③ {msg}", stage=2, percent=70),
                        require_timestamps=False,
                    )
                else:
                    whisper_url, whisper_model = _whisper_configuration(model_override=asr_model)
                    used_model = whisper_model
                    update(f"③ 正在调用本地 GPU Whisper ({whisper_model}) 极速转写…", stage=2, percent=55)
                    asr_res = await _project_local_whisper(
                        pid + "/intake-asr",
                        media_file,
                        base_url=whisper_url,
                        transcription_path=_whisper_transcription_path(),
                        model=whisper_model,
                        language="zh",
                        token=token,
                        progress=lambda msg: update(f"③ {msg}", stage=2, percent=70),
                    )
                transcript = str(asr_res.get("text") or "").strip()
            elif asr_engine == "bailian":
                update(f"② 正在调用阿里云百炼异步转写 ({used_model}) 提取口播文案…", stage=1, percent=45)
                asr_out = await transcribe_bailian_filetrans(
                    store,
                    media_url_src,
                    token,
                    lambda msg: update(msg, stage=2, percent=70),
                    model=used_model,
                    project_dir=src_dir,
                    project_id=pid,
                )
                transcript = str(asr_out.get("text") or "").strip()
                if asr_out.get("attempt_id"):
                    transcript_refs.append(asr_out["attempt_id"])
            else:
                used_model = get_intake_config(store).get("doubao_resource", "")
                update("② 正在调用豆包 V3 语音识别提取口播文案…", stage=1, percent=45)
                asr_out = await transcribe_via_doubao_asr(
                    store,
                    media_url_src,
                    token,
                    lambda msg: update(msg, stage=2, percent=70),
                    project_dir=proj_dir,
                    project_id=pid,
                )
                transcript = str(asr_out.get("text") or "").strip()
                if asr_out.get("attempt_id"):
                    transcript_refs.append(asr_out["attempt_id"])
            token.check()
            if not transcript:
                raise ValueError("本次转写没有识别到有效文案")

        # ── STAGE 3: AI Calibration ──
        should_calibrate = (step_mode == "calibrate") or (
            step_mode == "all" and ai_calibrate
        )
        calibrated_ok = False
        raw_transcript = transcript
        if should_calibrate:
            if not transcript:
                raise ValueError("当前尚无已识别的原始文案，请先执行「仅识别语音文案」")
            update("④ 正在使用 AI 大模型校准错别字、标点并智能分段…", stage=3, percent=84)
            try:
                cal_cfg = _get_project_llm_profile(proj, llm_model_spec, role="calibration")
                cal_api = API(store, cal_cfg, token, lambda msg: update(f"④ {msg}", stage=3, percent=90))
                ctx_lines = [
                    f"视频标题：{info.get('title', '')}",
                    f"封面主标题：{info.get('cover_main_title', '')}",
                    f"封面副标题：{info.get('cover_sub_title', '')}",
                    f"视频简介：{video_reference(info)['description']}",
                    f"标签：{', '.join(info.get('tags') or [])}",
                    "",
                    "待校准的原始口播识别文本：",
                    transcript,
                ]
                calibrated = (await _limited("text", cal_api.llm, INTAKE_CALIBRATION_SYSTEM_PROMPT, "\n".join(ctx_lines), proj.id)).strip()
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
            if should_calibrate:
                transcript, _used_ai_para = await _format_text_paragraphs_ai(
                    proj, transcript, token=token, llm_model_spec=llm_model_spec, role="calibration"
                )
            else:
                transcript = _rule_format_paragraphs(transcript)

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
        if used_model:
            info_clean["asr_model"] = used_model
        info_clean["ai_calibrated"] = calibrated_ok
        if calibrated_ok:
            info_clean["transcript_reference"] = raw_transcript
            info_clean["transcript_flags"] = _copy_review_flags(raw_transcript, transcript, proj.book_name, proj.person_name)
        current = bridge.active_task.get() or {}
        transcript_refs = list(dict.fromkeys([*transcript_refs, *current.get("transcription_attempts", [])]))

        def apply_transcript(latest):
            check_source(latest)
            latest_info = dict(info_clean)
            if calibrated_ok or latest.original_text.strip() or latest.working_text.strip() or latest.shots:
                latest_info["pending_transcript"] = transcript
                latest_info["pending_transcription_cost_attempts"] = transcript_refs
                latest_info["transcription_cost_attempts"] = applied_refs
            else:
                if latest.working_text != transcript:
                    latest.voice_script = ""
                latest.original_text = latest.working_text = transcript
                latest_info.pop("pending_transcript", None)
                latest_info.pop("pending_transcription_cost_attempts", None)
                latest_info["transcription_cost_attempts"] = transcript_refs
            if share_url:
                latest.source_url = share_url
            latest.intake_info = latest_info

        proj = _save_scoped_result(pid, apply_transcript)
        atomic_json(src_dir / "video_info.json", proj.intake_info)
        update("⑤ 视频解析与口播识别完成", stage=4, percent=100)
        return {"project": _project_payload(proj), "intake_info": proj.intake_info}

    operation = digest([share_url, step_mode, force_fetch, asr_engine, asr_model, ai_calibrate, llm_model_spec, vision_model,
                        payload.get("cover_ocr")])[:24]
    rec = tasks.submit("intake", work, project_id=pid, lane="intake", operation=f"{step_mode}:{operation}",
                       initial_message="等待抓取视频基本信息…" if step_mode == "fetch" else "等待处理视频链接与口播文案…")
    return _task_submission(rec)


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
            if proj.working_text != formatted:
                proj.voice_script = ""
            proj.working_text = formatted
        proj.touch()
        store.save(proj)
        return {"text": formatted, "used_ai": used_ai, "project": _project_payload(proj)}
    return {"text": formatted, "used_ai": used_ai}


@app.post("/api/projects/{pid}/intake/apply")
def api_apply_intake(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    if payload.get("updated") and payload["updated"] != project.updated:
        raise bridge.ProjectConflict()
    info = dict(project.intake_info)
    transcript = str(info.pop("pending_transcript", "") or "").strip()
    if not transcript or info.get("share_url") != project.source_url:
        raise HTTPException(status_code=409, detail="没有与当前链接匹配的待应用文案")
    project.original_text = transcript
    info["transcription_cost_attempts"] = info.pop("pending_transcription_cost_attempts", [])
    if not project.working_text.strip() and not project.shots:
        if project.working_text != transcript:
            project.voice_script = ""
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


def _complete_copy_candidate(api, source: str, candidate: str, *, minimum_retained: float) -> None:
    if getattr(api, "llm_finish_reason", None) in {"length", "max_tokens"}:
        raise ValueError("模型输出达到长度上限，正文可能不完整，请重新生成")
    if content_char_count(candidate) < content_char_count(source) * minimum_retained:
        raise ValueError("模型返回的正文缩短过多，可能缺失内容，请重新生成")


def _copy_numeric_changed(before: str, after: str) -> bool:
    return re.findall(r"\d+(?:\.\d+)?", before or "") != re.findall(r"\d+(?:\.\d+)?", after or "")


def _copy_request(project, role, source_mode="original", prompt_id=""):
    if role in ("review", "preflight", "targeted_revise") or source_mode == "working":
        source = (project.working_text or project.original_text).strip()
    else:
        source = (project.original_text or project.working_text).strip()
    if role == "review":
        system = prompts.get(37)
    elif role == "preflight":
        system = PREFLIGHT_SYSTEM
    elif role == "clean":
        system = copy_pipeline.CLEAN_SOURCE_SYSTEM
    elif prompt_id == copy_pipeline.BUILTIN_STORYTELLER_PROMPT_ID:
        system = copy_pipeline.STORYTELLER_V52_PERSONA + "\n当前图书赛道：" + str(project.category or "general")
    elif prompt_id:
        prompts.sync_overrides()
        if not prompts.data.get(prompt_id, {}).get("studio_rewrite_template"):
            raise ValueError("请选择可用于二创的提示词")
        system = prompts.get(prompt_id)
        system += "\n当前图书赛道：" + str(project.category or "general")
    else:
        system = prompts.role(project.category, "rewrite")
    if role not in ("preflight", "clean") and project.book_name.strip():
        system += f"\n本项目填写的书名为《{project.book_name.strip()}》。遇到原文未给出的书目信息时请保留不确定性。"
    signature = digest([role, project.original_text, project.working_text, project.category,
                        project.book_name, project.person_name, system])
    if role == "rewrite" and source_mode == "working":
        signature = digest([signature, source_mode])
    return source, system, signature


@app.post("/api/projects/{pid}/copy/clean")
async def api_project_copy_clean(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text = (proj.original_text or proj.working_text or "").strip()
        if not source_text:
            raise ValueError("请先填写原始文案")
        _, system, signature = _copy_request(proj, "clean", "original", "")
        cfg = _recreation_stage_profile(proj, "recreation_review", _get_project_llm_profile(proj))
        update("正在按主题逻辑整理对标稿（分段、纠错、去引流）…", stage=0, percent=35)
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=65))
        raw = await _limited("text", api.llm, system, source_text, proj.id + "/copy-clean")
        token.check()
        cleaned = copy_pipeline.extract_clean_copy_text(raw)
        if not cleaned:
            raise ValueError("模型未返回整理后的有效正文")
        _complete_copy_candidate(api, source_text, cleaned, minimum_retained=0.65)
        flags = _copy_review_flags(source_text, cleaned, proj.book_name, proj.person_name)
        update("对标稿整理完成，请核对后应用到左侧原文", stage=1, percent=100)
        return {
            "copy_candidate": {
                "role": "clean",
                "before": source_text,
                "after": cleaned,
                "source_mode": "original",
                "prompt_id": "",
                "source_label": "整理前原始逐字稿",
                "input_signature": signature,
                "flags": flags,
                "numeric_changed": _copy_numeric_changed(source_text, cleaned),
                "length_warning": False,
                "requires_ack": False,
                "rounds_tried": 1,
            }
        }

    rec = tasks.submit("copy_clean", work, project_id=pid, initial_message="正在整理对标稿…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/rewrite")
@queue_dispatch.operation(
    "rewrite",
    "llm_model mode prompt_id role source_mode template_id text rewrite_mode rounds round_models intensity embed_book opening_like_cta",
)
async def api_project_rewrite(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    role = str(payload.get("role") or "rewrite").strip()
    if role not in ("rewrite", "review"):
        raise HTTPException(status_code=400, detail="role 仅支持 rewrite 或 review")

    source_mode = str(payload.get("source_mode") or "original")
    if source_mode not in ("original", "working"):
        raise HTTPException(status_code=400, detail="请选择原稿或当前工作稿")

    prompt_id = str(payload.get("prompt_id") or "").strip() if role == "rewrite" else ""
    rewrite_mode = str(payload.get("rewrite_mode") or "fast_single").strip()
    if rewrite_mode not in ("multi_round", "fast_single"):
        rewrite_mode = "multi_round"
    raw_rounds = payload.get("rounds")
    round_count = 4 if str(raw_rounds or _configured_copy_rewrite_rounds()).strip() == "4" else 3
    round_models = payload.get("round_models") if isinstance(payload.get("round_models"), list) else None
    intensity = str(payload.get("intensity") or "deep").strip()
    embed_book = bool(payload.get("embed_book", False))
    opening_like_cta = bool(payload.get("opening_like_cta", False))

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text, system, signature = _copy_request(proj, role, source_mode, prompt_id)
        if not source_text:
            raise ValueError("请先填写原始文案")
        cfg = _recreation_stage_profile(proj, "recreation_review", _get_project_llm_profile(proj))
        update(
            "正在使用 AI 改写二创文案…" if role == "rewrite" else "正在使用 AI 检查润色文案…",
            stage=0,
            percent=10,
        )
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=40))
        length_warning = False
        rounds_tried = 1
        round_trace: list[dict[str, Any]] = []
        blueprint_summary: dict[str, Any] = {}
        protected_terms = [t for t in (proj.book_name, proj.person_name) if str(t or "").strip()]
        reference_source = (proj.original_text or source_text).strip()
        target_chars = len(source_text.strip())

        if role == "review":
            raw = await _limited("text", api.llm, system, source_text, proj.id)
            token.check()
            _, separator, result = raw.partition("---整理后的完整文案---")
            if not separator or not result.strip() or getattr(api, "llm_finish_reason", None) in ("length", "max_tokens"):
                update("检查结果缺少完整正文", stage=1, percent=100)
                return {"copy_review_raw": raw}
        elif rewrite_mode == "multi_round":
            round_profiles = _resolve_rewrite_round_profiles(proj, round_count, round_models)
            rounds_tried = len(round_profiles)
            r1_cfg = round_profiles[0]
            r1_api = API(store, r1_cfg, token, lambda msg: update(msg, stage=0, percent=18))

            update("第 1 步：正在提取爆款叙事骨架与事实账本…", stage=0, percent=15)
            bp_raw = await _limited(
                "text",
                r1_api.llm,
                copy_pipeline.BLUEPRINT_EXTRACT_SYSTEM,
                source_text,
                f"{proj.id}/copy-blueprint",
            )
            token.check()
            blueprint = copy_pipeline.parse_blueprint_json(bp_raw)
            blueprint_summary = copy_pipeline.summarize_blueprint(blueprint)

            current_draft = source_text
            for idx, r_cfg in enumerate(round_profiles, 1):
                token.check()
                r_model_label = f"{r_cfg.get('name') or r_cfg.get('id')} / {r_cfg.get('model') or ''}".strip(" /")
                pct = min(92, 20 + int(idx * (70 / len(round_profiles))))
                update(f"正在执行第 {idx}/{len(round_profiles)} 轮跨模型改写（{r_model_label}）…", stage=0, percent=pct)
                r_api = API(store, r_cfg, token, lambda msg, p=pct: update(msg, stage=0, percent=p))

                overlap_before = (
                    copy_pipeline.analyze_copy_overlap(reference_source, current_draft, protected_terms=protected_terms)
                    if idx >= 3
                    else None
                )
                flags_before = (
                    _copy_review_flags(source_text, current_draft, proj.book_name, proj.person_name)
                    if idx >= 3
                    else None
                )
                round_sys = copy_pipeline.build_round_system_prompt(
                    idx,
                    len(round_profiles),
                    base_system=system,
                    intensity=intensity,
                    embed_book=embed_book,
                    opening_like_cta=opening_like_cta,
                    book_name=proj.book_name,
                    target_chars=target_chars,
                    blueprint=blueprint if idx == 1 else None,
                    overlap_report=overlap_before,
                    flags=flags_before,
                )
                if idx == 1 and blueprint:
                    user_msg = (
                        "请根据以下结构化蓝图与硬事实账本，完全脱离原句重新创作口播稿：\n"
                        + json.dumps(blueprint, ensure_ascii=False, indent=2)
                    )
                elif idx == 1:
                    user_msg = source_text
                else:
                    facts_hint = ""
                    if blueprint and blueprint.get("must_keep_facts"):
                        facts_hint = "\n\n【必须锁定的核心事实】\n- " + "\n- ".join(
                            str(f) for f in blueprint["must_keep_facts"][:15]
                        )
                    user_msg = f"【上一轮稿件】\n{current_draft}{facts_hint}"

                raw = await _limited("text", r_api.llm, round_sys, user_msg, f"{proj.id}/rewrite-multi-r{idx}")
                token.check()
                if getattr(r_api, "llm_finish_reason", None) in ("length", "max_tokens"):
                    if idx == 1:
                        raise ValueError("第 1 轮改写返回被截断，请缩短原文或更换模型后重试")
                    round_trace.append({
                        "round": idx,
                        "model": r_model_label,
                        "status": "truncated_kept_prev",
                        "chars": len(current_draft),
                        "overlap_pct": copy_pipeline.analyze_copy_overlap(
                            reference_source, current_draft, protected_terms=protected_terms
                        )["estimated_overlap_pct"],
                    })
                    continue
                cleaned = copy_pipeline.extract_clean_copy_text(raw)
                if not cleaned:
                    if idx == 1:
                        raise ValueError("第 1 轮改写未返回有效正文")
                    continue
                current_draft = cleaned
                step_overlap = copy_pipeline.analyze_copy_overlap(
                    reference_source, current_draft, protected_terms=protected_terms
                )
                round_trace.append({
                    "round": idx,
                    "model": r_model_label,
                    "status": "ok",
                    "chars": len(current_draft),
                    "overlap_pct": step_overlap["estimated_overlap_pct"],
                })

            result = current_draft
            ratio = len(result.strip()) / max(1, target_chars)
            if not 0.85 <= ratio <= 1.15:
                length_warning = True
        else:
            valid_candidates: list[tuple[float, int, str]] = []
            fallback_candidates: list[tuple[float, int, str, float]] = []
            truncated_count = 0
            single_sys = copy_pipeline.build_round_system_prompt(
                1,
                1,
                base_system=system,
                intensity=intensity,
                embed_book=embed_book,
                opening_like_cta=opening_like_cta,
                book_name=proj.book_name,
                target_chars=target_chars,
            )
            for round_no in range(1, 4):
                rounds_tried = round_no
                token.check()
                round_system = single_sys if round_no == 1 else (
                    single_sys
                    + f"\n\n这是第 {round_no}/3 轮改写。上轮字数不符合原文要求，请修正后只输出正文。"
                )
                if round_no > 1:
                    update(f"首轮字数超出范围，正在进行第 {round_no}/3 轮改写…", stage=0, percent=20 + round_no * 20)
                raw = await _limited("text", api.llm, round_system, source_text, proj.id if round_no == 1 else f"{proj.id}/rewrite-r{round_no}")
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
        overlap_report = copy_pipeline.analyze_copy_overlap(
            reference_source, revised, protected_terms=protected_terms
        )
        if length_warning:
            ratio_pct = round(len(revised) / max(1, len(source_text.strip())) * 100)
            band_label = "±15%" if rewrite_mode == "multi_round" else "±20%"
            flags = [
                f"字数超出 {band_label} 建议范围（原文 {len(source_text.strip())} 字，候选 {len(revised)} 字，比例 {ratio_pct}%），请人工核对后再决定是否应用"
            ] + flags
        update("候选文案已生成，等待确认", stage=1, percent=100)
        return {"copy_candidate": {"role": role, "before": source_text, "after": revised,
                                    "source_mode": source_mode, "prompt_id": prompt_id,
                                    "rewrite_mode": rewrite_mode,
                                    "source_label": "原稿" if not proj.working_text or (
                                        role == "rewrite" and source_mode == "original" and proj.original_text
                                    ) else "当前工作稿",
                                    "input_signature": signature,
                                    "flags": flags,
                                    "numeric_changed": numeric_changed,
                                    "length_warning": length_warning,
                                    "requires_ack": bool(length_warning or numeric_changed),
                                    "rounds_tried": rounds_tried,
                                    "round_trace": round_trace,
                                    "overlap_report": overlap_report,
                                    "blueprint_summary": blueprint_summary}}

    rec = tasks.submit("rewrite", work, project_id=pid, initial_message="正在处理文案…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/copy/targeted-revise")
async def api_project_targeted_revise(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    flagged_phrases = [str(x).strip() for x in (payload.get("flagged_phrases") or []) if str(x).strip()]
    prompt_id = str(payload.get("prompt_id") or "").strip()
    embed_book = bool(payload.get("embed_book", False))
    opening_like_cta = bool(payload.get("opening_like_cta", False))

    async def work(token, update):
        proj = _load_project_or_404(pid)
        current_text, base_system, signature = _copy_request(proj, "targeted_revise", "working", prompt_id)
        if not current_text:
            raise ValueError("请先填写口播文案")
        reference_source = (proj.original_text or current_text).strip()
        protected_terms = [t for t in (proj.book_name, proj.person_name) if str(t or "").strip()]
        if not flagged_phrases:
            auto_overlap = copy_pipeline.analyze_copy_overlap(reference_source, current_text, protected_terms=protected_terms)
            flagged_phrases.extend(auto_overlap.get("flagged_phrases") or [])
        round_profiles = _resolve_rewrite_round_profiles(proj, _configured_copy_rewrite_rounds())
        cfg = round_profiles[-1]
        update("正在按标红片段执行局部定向降重…", stage=0, percent=35)
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=65))
        sys_prompt = copy_pipeline.build_targeted_revise_prompt(
            base_system,
            flagged_phrases=flagged_phrases,
            book_name=proj.book_name,
            embed_book=embed_book,
            opening_like_cta=opening_like_cta,
            target_chars=len(current_text),
        )
        raw = await _limited("text", api.llm, sys_prompt, current_text, f"{proj.id}/copy-targeted-revise")
        token.check()
        revised = copy_pipeline.extract_clean_copy_text(raw)
        if not revised:
            raise ValueError("定向降重未返回有效正文")
        _complete_copy_candidate(api, current_text, revised, minimum_retained=0.8)
        flags = _copy_review_flags(current_text, revised, proj.book_name, proj.person_name)
        numeric_changed = _copy_numeric_changed(current_text, revised)
        overlap_report = copy_pipeline.analyze_copy_overlap(reference_source, revised, protected_terms=protected_terms)
        update("定向降重候选稿已生成，请核对", stage=1, percent=100)
        return {
            "copy_candidate": {
                "role": "targeted_revise",
                "before": current_text,
                "after": revised,
                "source_mode": "working",
                "prompt_id": prompt_id,
                "source_label": "降重前工作稿",
                "input_signature": signature,
                "flags": flags,
                "numeric_changed": numeric_changed,
                "length_warning": False,
                "requires_ack": bool(numeric_changed),
                "rounds_tried": 1,
                "overlap_report": overlap_report,
            }
        }

    rec = tasks.submit("copy_targeted_revise", work, project_id=pid, initial_message="正在执行定向降重…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/copy/wenpp-check")
async def api_project_wenpp_check(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text = str(payload.get("source_text") or proj.original_text or "").strip()
        candidate_text = str(payload.get("candidate_text") or _copy_text_for_review(proj) or "").strip()
        if not source_text or not candidate_text:
            raise ValueError("原文和待检工作稿都不能为空")
        copy_sha = hashlib.sha256(candidate_text.encode("utf-8")).hexdigest()
        evidence_dir = store.root / "projects" / proj.id / "wenpp"
        evidence_path = evidence_dir / f"wenpp-{copy_sha[:8]}-{int(time.time())}.png"
        update("正在后台启动 Ego Lite 访问文PP执行全文检测…", stage=0, percent=30)
        token.check()
        result = await asyncio.to_thread(
            studio_wenpp.run_wenpp_check,
            source_text,
            candidate_text,
            evidence_path=evidence_path,
        )
        token.check()
        state = _wenpp_state_for_project(_load_project_or_404(pid), result)
        if result.get("status") == "completed" and not state.get("stale"):
            store.set_setting(f"studio_wenpp_check:{proj.id}", result)
            if result.get("passed"):
                update(f"文PP实测通过：相似度 {result.get('similarity')}%", stage=1, percent=100)
            else:
                update(f"文PP实测未达标：相似度 {result.get('similarity')}%（需严格 <10%）", stage=1, percent=100)
        else:
            update(result.get("message") or "文PP检测未完成", stage=1, percent=100)
        return {"wenpp_check": state}

    rec = tasks.submit("wenpp_check", work, project_id=pid, initial_message="正在运行文PP全文检测…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/copy/preflight")
@queue_dispatch.operation("copy_preflight", "text")
async def api_project_copy_preflight(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        source_text, system, signature = _copy_request(proj, "preflight")
        if not source_text:
            raise ValueError("请先填写口播文案")
        cfg = _recreation_stage_profile(proj, "recreation_review", _get_project_llm_profile(proj))
        update("正在进行保守合规预审（保留原文结构与数字）…", stage=0, percent=30)
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        raw = await _limited("text", api.llm, system, source_text, proj.id + "/copy-preflight")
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
    return _task_submission(rec)


def _copy_review_flags(before, after, *known_terms):
    pattern = r"《[^》]+》|\d+(?:[.,]\d+)*\s*[%％]?|[〇零一二两三四五六七八九十百千万亿]+(?=[年岁月日元次章页])"
    old, new = (set(re.findall(pattern, text)) for text in (before, after))
    flags = [f"原稿有、候选未找到：{value}" for value in sorted(old - new)]
    flags += [f"候选新增：{value}" for value in sorted(new - old)]
    flags += [f"已知专名出现次数变化：{term}" for term in known_terms if term and before.count(term) != after.count(term)]
    return flags[:30]


@app.post("/api/projects/{pid}/copy/recreate")
@queue_dispatch.operation("book_recreation", "mode source_mode regenerate stage previous_task_id edited_draft quick_tune reuse_outline rewrite_advice patch_mode fix_items publish_data")
async def api_project_book_recreation(pid: str, payload: dict[str, Any] = Body(default_factory=dict)):
    mode = payload.get("mode", "recreate")
    source_mode = payload.get("source_mode", "original")
    if mode not in book_recreation.VALID_MODES:
        raise HTTPException(status_code=400, detail="请选择有效的二创模式")
    stage = payload.get("stage", "all")
    if stage not in ("all", "auto", "source_review", "analyze", "outline", "write_draft", "draft_review", "complete_product") or (
        mode == "check" and stage not in ("all", "auto", "source_review")
    ):
        raise HTTPException(status_code=400, detail="请选择有效的二创步骤")
    complete_product = stage == "complete_product"
    quick_tune = str(payload.get("quick_tune") or "").strip()
    if len(quick_tune) > 1200:
        raise HTTPException(status_code=400, detail="微调指令不能超过 1200 字")
    try:
        publish_data = book_recreation.normalize_publish_data(payload.get("publish_data"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    regenerate = payload.get("regenerate") is True
    reuse_outline = payload.get("reuse_outline") is True
    advice = str(payload.get("rewrite_advice") or "").strip()[:1200]
    if stage == "auto" and reuse_outline and not quick_tune:
        stage = "write_draft"
    patch_mode = str(payload.get("patch_mode") or "").strip()
    if quick_tune and (mode != "recreate" or stage not in ("auto", "write_draft")):
        raise HTTPException(status_code=400, detail="请在当前改编稿上微调")
    structured_fix_items = book_recreation.normalize_fix_items(payload.get("fix_items"))
    fix_items = [item["instruction"] for item in structured_fix_items]
    edited_draft = payload.get("edited_draft")
    if edited_draft is not None:
        if stage != "draft_review" or not isinstance(edited_draft, dict):
            raise HTTPException(status_code=400, detail="请在成稿复查时提交修改后的候选")
        try:
            edited_draft = book_recreation.parse_draft(edited_draft)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    project = _load_project_or_404(pid)
    try:
        source = book_recreation.source_text(project, source_mode)
        brief = book_recreation.normalize_brief(store.setting("studio_book_recreation:" + pid, {}))
        if mode == "iterate":
            if not source and not publish_data:
                raise ValueError("发后复盘请至少填写发布数据或参考文案")
        elif not source or len(source) > book_recreation.MAX_SOURCE_CHARS:
            raise ValueError(f"请选择有内容的稿件，最多支持 {book_recreation.MAX_SOURCE_CHARS} 字符")
        if mode == "transfer" and not brief.get("transfer_target"):
            raise ValueError("机制迁移请填写要换成的书名、人物或新案例")
        cfg = _get_project_llm_profile(project, role="copy")
        review_cfg = _recreation_stage_profile(project, "recreation_review", cfg)
        write_cfg = _recreation_stage_profile(project, "recreation_write", cfg)
        routine_cfg = _get_routine_llm_profile(project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    signature = book_recreation.input_signature(project, source_mode, brief, cfg)
    content_sig = book_recreation.content_signature(project, source_mode, brief)
    source_sig = book_recreation.source_signature(source)
    previous = None
    required = None if quick_tune else {"outline": "source_review", "write_draft": "outline", "draft_review": "draft"}.get(stage)
    prev_tid = str(payload.get("previous_task_id") or "")
    if required or complete_product or (prev_tid and (stage in ("source_review", "analyze", "auto") or quick_tune)) or (
        copy_library.is_copy_document(pid) and (stage == "auto" or quick_tune)
    ):
        record = tasks.get(prev_tid) if prev_tid else None
        if record and record.get("project_id") == pid and record.get("status") == "succeeded":
            previous = (record.get("result") or {}).get("book_recreation")
        if copy_library.is_copy_document(pid):
            persisted = store.setting(f"{copy_library.LATEST_REPORT}:{pid}", None)
            if isinstance(persisted, dict) and (not prev_tid or persisted.get("task_id") == prev_tid):
                previous = persisted
        reference = previous.get("reference_text", source) if previous else source
        adopted = record and (quick_tune or stage in ("write_draft", "draft_review")) and book_recreation.can_resume_adopted(
            project, record, previous, reference, signature, allow_legacy=True,
        )
        same_source = bool(
            previous and previous.get("mode") == mode and previous.get("source_mode") == source_mode
            and (previous.get("source_signature") == source_sig or previous.get("input_signature") == signature)
        )
        if stage == "auto" or quick_tune or complete_product:
            resume_tune = (quick_tune and adopted and previous.get("mode") == mode
                           and previous.get("source_mode") == source_mode)
            if not same_source and not resume_tune:
                if (previous and mode == "recreate" and previous.get("mode") == "diagnose"
                        and previous.get("source_signature") == source_sig and previous.get("analysis")):
                    previous = {"analysis": previous["analysis"]}
                else:
                    previous = None
        else:
            if not previous or previous["mode"] != mode or previous.get("source_mode") != source_mode or (
                previous.get("input_signature") != signature and not adopted
            ):
                if required:
                    raise HTTPException(status_code=409, detail="原稿、资料或模型已变更，或上一步已失效，请重新检查原稿")
                previous = None
            if required and not previous.get(required):
                raise HTTPException(status_code=409, detail="请先完成上一步")
        if previous and (required or quick_tune or stage == "auto"):
            source = reference

    if complete_product:
        if mode != "recreate" or not previous or not previous.get("draft") or previous.get("product_complete"):
            raise HTTPException(409, "请先选择需要补齐带货段的当前稿件")
        if brief.get("content_goal") == "pure_content" or not (
            project.book_name.strip() and brief["selling_points"] and brief["purchase_entry"]
        ):
            raise HTTPException(400, "请先补齐书名、核心卖点和购买入口")
    if quick_tune and not (previous and previous.get("draft")):
        raise HTTPException(status_code=409, detail="没有匹配当前原稿的候选，请先生成正文再微调")
    if quick_tune and patch_mode == "targeted_fixes" and not structured_fix_items:
        raise HTTPException(status_code=400, detail="请选择要修改的体检项")

    task_ref = [""]

    def _save_progress(report_data, *, task_id="", task_status="succeeded", publish=None):
        if copy_library.is_copy_document(pid):
            tid = task_id or task_ref[0]
            prev_prog = store.setting(f"{copy_library.PROGRESS}:{pid}", None) or {}
            prev_last = str(prev_prog.get("last_succeeded_task_id") or "")
            prog = copy_library.materialize_progress(
                report_data, task_id=tid, status=task_status, updated=now(),
                last_succeeded_task_id=prev_last,
            )
            store.set_setting(f"{copy_library.PROGRESS}:{pid}", prog)
            if isinstance(report_data, dict):
                store.set_setting(f"{copy_library.LATEST_REPORT}:{pid}", {**report_data, "task_id": tid})
        if publish:
            publish(checkpoint=report_data)

    def _restore_progress_on_error():
        if not copy_library.is_copy_document(pid):
            return
        prev_prog = store.setting(f"{copy_library.PROGRESS}:{pid}", None) or {}
        last_tid = str(prev_prog.get("last_succeeded_task_id") or "")
        saved_report = None
        persisted = store.setting(f"{copy_library.LATEST_REPORT}:{pid}", None)
        if isinstance(persisted, dict):
            saved_report = persisted
        elif last_tid:
            rec = tasks.get(last_tid)
            if rec and rec.get("project_id") == pid and rec.get("status") == "succeeded":
                saved_report = (rec.get("result") or {}).get("book_recreation")
        if saved_report:
            restored = copy_library.materialize_progress(
                saved_report, task_id=last_tid, status="succeeded", updated=now(),
                last_succeeded_task_id=last_tid,
            )
        else:
            restored = copy_library.default_progress()
            restored["updated"] = now()
        store.set_setting(f"{copy_library.PROGRESS}:{pid}", restored)

    async def work(token, update):
        source_context = model_costs.recreation_source.set((
            book_recreation.source_signature(source),
            model_costs.clean_refs((project.intake_info or {}).get("transcription_cost_attempts")),
        ))
        try:
            return await _work_inner(token, update)
        except Exception:
            _restore_progress_on_error()
            raise
        finally:
            model_costs.recreation_source.reset(source_context)

    async def _work_inner(token, update):
        review_api = API(store, review_cfg, token, lambda msg: update(msg))
        write_api = write_cfg is review_cfg and review_api or API(store, write_cfg, token, lambda msg: update(msg))
        routine_api = routine_cfg is review_cfg and review_api or API(store, routine_cfg, token, lambda msg: update(msg))
        context = {"book_name": project.book_name, "category": project.category, "brief": brief}
        intake = project.intake_info if isinstance(project.intake_info, dict) else {}
        reference = intake.get("source_video") if copy_library.is_copy_document(pid) else video_reference(intake)
        if isinstance(reference, dict) and (reference.get("description") or reference.get("tags")):
            context["reference_video"] = {
                "description": str(reference.get("description") or "")[:1200],
                "tags": book_recreation.normalize_video_tags(reference.get("tags"), limit=15),
            }
        is_pure_content = brief.get("content_goal") == "pure_content"
        pure_content_notice = (
            "\n\n【纯内容模式】检查与拆解仍提取有依据的书名、作者和书籍看点，作为独立资料。"
            "口播稿不新增推销或购买引导。不要因缺少营销资料而扣分，也不要补猜书目信息。"
            if is_pure_content
            else ""
        )
        entry_notice = book_recreation.purchase_entry_guidance(brief)

        async def step(step_name, progress, message, system, data, parse, *, reuse):
            if step_name == "patch_draft":
                step_cfg, step_api = routine_cfg, routine_api
            else:
                use_write = not quick_tune and step_name in ("outline", "write_draft", "write_variants", "write_series")
                step_cfg = write_cfg if use_write else review_cfg
                step_api = write_api if use_write else review_api
            update(message, phase=step_name, percent=progress)
            inputs_context = context
            if step_name == "patch_draft":
                inputs_context = {"book_name": project.book_name, "purchase_entry": brief.get("purchase_entry")}
            elif quick_tune:
                inputs_context = {key: value for key, value in context.items() if key != "reference_video"}
            user = json.dumps({**inputs_context, **data}, ensure_ascii=False)
            scope = f"{pid}/book-recreation/{step_name}"
            if reuse:
                inputs = llm_input_variants(step_cfg, digest(system), user)[0]
                for row in store.matching_attempts("llm", scope, digest(inputs)):
                    if row["status"] == "succeeded":
                        saved = json.loads(row["data"])
                        try:
                            res_obj = parse(book_recreation.parse_object(saved.get("raw_output"), saved.get("finish_reason")))
                        except ValueError:
                            continue
                        bridge.record_cache_hit("book_recreation", step_cfg)
                        return res_obj
            raw = await _limited("text", step_api.llm, system, user, scope)
            token.check()
            return parse(book_recreation.parse_object(raw, getattr(step_api, "llm_finish_reason", None)))

        result = {
            "mode": mode, "source_mode": source_mode, "version": book_recreation.VERSION,
            "content_goal": brief.get("content_goal", ""),
            "purchase_entry": brief.get("purchase_entry", ""),
            "input_signature": signature, "source_signature": source_sig,
            "source_effective_chars": book_recreation.effective_char_count(source),
        }
        if source_mode == "working":
            result["reference_text"] = source
        if previous and previous.get("analysis"):
            result["analysis"] = previous["analysis"]
        if mode == "iterate":
            diag = await step(
                "iterate", 40, "正在定位播放与转化漏斗瓶颈…", book_recreation.ITERATE_DIAGNOSE,
                {"publish_data": publish_data, "source": source or ""},
                book_recreation.parse_iteration_diagnosis, reuse=not regenerate,
            )
            result["iteration_diagnosis"] = diag
            update("发后复盘诊断已完成", phase="iterate", percent=100)
            _save_progress(result)
            return {"book_recreation": result}

        if stage == "analyze" or mode == "diagnose":
            if previous and previous.get("source_review"):
                result["source_review"] = previous["source_review"]
            result["analysis"] = await step("analyze", 20, "正在拆解开头、情绪和商品承接…",
                                            book_recreation.ANALYZE_SOURCE, {"source": source},
                                            book_recreation.parse_analysis, reuse=not regenerate)
            update("拆解完成，可以查看结构交接卡", phase="analyze", percent=100)
            _save_progress(result)
            return {"book_recreation": result}

        draft_only = bool(quick_tune) or stage in ("draft_review", "write_draft", "complete_product")
        same_content_goal = (previous or {}).get("content_goal", "") == brief.get("content_goal", "")
        same_purchase_entry = (previous or {}).get("purchase_entry", "") == brief.get("purchase_entry", "")
        can_reuse_source_review = (
            previous and previous.get("source_review") and same_content_goal and same_purchase_entry
            and not (stage == "source_review" and regenerate)
        )
        source_review = (previous.get("source_review") or {}) if draft_only or can_reuse_source_review else await step(
            "source_review", 10, "正在帮您挑错别字和检查原稿…", book_recreation.REVIEW_SOURCE + pure_content_notice + entry_notice,
            {"source": source, "mode": mode, "purchase_entry": brief.get("purchase_entry", "")},
            lambda data: book_recreation.parse_source_review(data, source, brief, for_recreation=mode == "recreate"),
            reuse=stage in ("all", "auto") or not regenerate,
        )
        if draft_only and not (same_content_goal and same_purchase_entry):
            source_review = {}
        if source_review:
            result["source_review"] = source_review
        if mode == "check" or stage == "source_review":
            update("原稿检查已完成", phase="source_review", percent=100)
            _save_progress(result)
            return {"book_recreation": result}
        if not draft_only:
            _save_progress(result, task_status="running", publish=update)

        if stage == "auto" and "analysis" not in result and not draft_only:
            result["analysis"] = await step("analyze", 22, "正在拆解这条内容为什么火…",
                                            book_recreation.ANALYZE_SOURCE, {"source": source},
                                            book_recreation.parse_analysis, reuse=not regenerate)
            _save_progress(result, task_status="running", publish=update)

        target = book_recreation.length_target(source, brief)
        if target:
            result["length_target"] = target
        draft_input = {
            "source_review": source_review,
            "source_chars": result["source_effective_chars"],
            "length_target": target,
            "product_complete": True if is_pure_content else bool(project.book_name and brief["selling_points"] and brief["purchase_entry"]),
        }
        if "analysis" in result:
            draft_input["analysis_card"] = result["analysis"]

        if stage == "outline":
            result["outline"] = await step("outline", 20, "正在设计新切口和提纲…", book_recreation.DESIGN_OUTLINE + pure_content_notice + entry_notice,
                                           draft_input, book_recreation.parse_outline, reuse=not regenerate)
            update("重构提纲已生成，等待确认", phase="outline", percent=100)
            _save_progress(result)
            return {"book_recreation": result}

        if mode == "variants" and stage in ("all", "auto"):
            raw_variants = await step(
                "write_variants", 45, "正在生成 3 个不同切口与结构的赛马版本…",
                book_recreation.WRITE_VARIANTS + pure_content_notice + entry_notice, draft_input,
                book_recreation.parse_variants, reuse=not regenerate,
            )
            checked_variants = []
            result["variants"] = raw_variants
            result["draft"] = raw_variants[0]["draft"]
            _save_progress(result, task_status="running", publish=update)
            for idx, v in enumerate(raw_variants):
                v_draft = v["draft"]
                v_text = "\n\n".join([v_draft["hooks"][0], *v_draft["paragraphs"]])
                v_metrics = recreation_metrics.analyze_recreation(
                    source, v_text, polyphone_watchlist=book_recreation.POLYPHONE_WATCHLIST,
                )
                v_review = await step(
                    f"draft_review_v{idx + 1}", 65 + idx * 10, f"正在独立复查 {v['label']}…",
                    book_recreation.REVIEW_DRAFT + pure_content_notice + entry_notice,
                    {"source": source, "source_review": source_review, "draft": v_draft, "mechanical_metrics": v_metrics},
                    lambda data, d=v_draft: book_recreation.parse_draft_review(data, d, brief),
                    reuse=not regenerate,
                )
                checked_variants.append({**v, "metrics": v_metrics, "draft_review": v_review})
                result["variants"] = [*checked_variants, *raw_variants[idx + 1:]]
                _save_progress(result, task_status="running", publish=update)
            result["variants"] = checked_variants
            first_ok = next((v for v in checked_variants if not v["draft_review"]["blocked"]), checked_variants[0])
            result["draft"] = first_ok["draft"]
            result["metrics"] = first_ok["metrics"]
            result["draft_review"] = first_ok["draft_review"]
            result["product_complete"] = draft_input["product_complete"]
            update("多版本赛马已复查完成", phase="draft_review", percent=100)
            _save_progress(result)
            resp = {"book_recreation": result}
            if any(not v["draft_review"]["blocked"] for v in checked_variants):
                resp["copy_candidate"] = {
                    "role": "book_recreation",
                    "source_mode": source_mode,
                    "input_signature": signature,
                    "content_signature": content_sig,
                }
            return resp

        if mode == "series" and stage in ("all", "auto"):
            raw_episodes = await step(
                "write_series", 45, "正在生成独立成立的上下集系列稿…",
                book_recreation.WRITE_SERIES + pure_content_notice + entry_notice, {**draft_input, "episodes_count": brief.get("series_episodes") or "2"},
                book_recreation.parse_series, reuse=not regenerate,
            )
            checked_episodes = []
            result["episodes"] = raw_episodes
            result["draft"] = raw_episodes[0]["draft"]
            _save_progress(result, task_status="running", publish=update)
            for idx, ep in enumerate(raw_episodes):
                ep_draft = ep["draft"]
                ep_text = "\n\n".join([ep_draft["hooks"][0], *ep_draft["paragraphs"]])
                ep_metrics = recreation_metrics.analyze_recreation(
                    source, ep_text, polyphone_watchlist=book_recreation.POLYPHONE_WATCHLIST,
                )
                ep_review = await step(
                    f"draft_review_ep{idx + 1}", 65 + idx * 10, f"正在复查 {ep['title']}…",
                    book_recreation.REVIEW_DRAFT + pure_content_notice + entry_notice,
                    {"source": source, "source_review": source_review, "draft": ep_draft, "mechanical_metrics": ep_metrics},
                    lambda data, d=ep_draft: book_recreation.parse_draft_review(data, d, brief),
                    reuse=not regenerate,
                )
                checked_episodes.append({**ep, "metrics": ep_metrics, "draft_review": ep_review})
                result["episodes"] = [*checked_episodes, *raw_episodes[idx + 1:]]
                _save_progress(result, task_status="running", publish=update)
            result["episodes"] = checked_episodes
            first_ok = next((ep for ep in checked_episodes if not ep["draft_review"]["blocked"]), checked_episodes[0])
            result["draft"] = first_ok["draft"]
            result["metrics"] = first_ok["metrics"]
            result["draft_review"] = first_ok["draft_review"]
            result["product_complete"] = draft_input["product_complete"]
            update("上下集系列稿已复查完成", phase="draft_review", percent=100)
            _save_progress(result)
            resp = {"book_recreation": result}
            if any(not ep["draft_review"]["blocked"] for ep in checked_episodes):
                resp["copy_candidate"] = {
                    "role": "book_recreation",
                    "source_mode": source_mode,
                    "input_signature": signature,
                    "content_signature": content_sig,
                }
            return resp

        if mode == "self_retest":
            draft_input["retest_strategy"] = brief.get("retest_strategy") or "same_product_new_angle"
        elif mode == "transfer":
            draft_input["transfer_target"] = brief.get("transfer_target") or ""

        ep_pos = book_recreation.detect_episode_position(project.title, source, brief)
        draft_input["episode_position"] = ep_pos

        keep_outline = stage == "write_draft" or (
            previous and previous.get("input_signature") == signature and (draft_only or not regenerate)
        )
        if keep_outline and previous and previous.get("outline"):
            result["outline"] = draft_input["outline"] = previous["outline"]
        if "outline" not in result and stage == "auto" and not draft_only:
            result["outline"] = draft_input["outline"] = await step(
                "outline", 35, "正在换个新角度设计提纲…", book_recreation.DESIGN_OUTLINE + pure_content_notice + entry_notice,
                draft_input, book_recreation.parse_outline, reuse=not regenerate,
            )
        if "outline" in result and not draft_only:
            _save_progress(result, task_status="running", publish=update)

        write_system = book_recreation.build_write_prompt(
            brief,
            quick_tune=advice,
            episode_position=ep_pos,
        )
        if quick_tune:
            result["quick_tune"] = quick_tune

        def add_draft(draft_obj):
            full_text = "\n\n".join([draft_obj["hooks"][0], *draft_obj["paragraphs"]])
            metrics = recreation_metrics.analyze_recreation(
                source, full_text, polyphone_watchlist=book_recreation.POLYPHONE_WATCHLIST,
            )
            if isinstance(previous, dict) and isinstance(previous.get("draft"), dict) and any(
                draft_obj.get(k) != previous["draft"].get(k) for k in ("hooks", "paragraphs")
            ):
                draft_obj.pop("voice_script", None)
                draft_obj.pop("voice_script_notes", None)
                draft_obj.pop("voice_script_hook_index", None)
                draft_obj.pop("voice_script_source_hash", None)
            result.update(
                draft=draft_obj,
                metrics=metrics,
                long_paragraphs=book_recreation.paragraph_warnings(draft_obj),
                product_complete=draft_input["product_complete"],
            )
            if not result["product_complete"] and not is_pure_content:
                book = project.book_name.strip() or "[书名]"
                result["product_placeholder"] = f"想继续读这一类故事，可以了解《{book}》。[真实卖点]，详情见[实际购买入口]。"

        if quick_tune and patch_mode != "targeted_fixes":
            base = previous["draft"]
            hooks_only = quick_tune == "stronger_hook"
            prompt = book_recreation.TUNE_HOOKS if hooks_only else book_recreation.TUNE_DRAFT
            draft_obj = await step(
                "write_draft", 45, "正在按意见微调正文…",
                prompt + pure_content_notice + entry_notice,
                {"quick_tune": book_recreation.resolve_quick_tune(quick_tune),
                 "hooks": base["hooks"], "paragraphs": base["paragraphs"],
                 "product_complete": draft_input["product_complete"]},
                lambda data: book_recreation.parse_tuned_draft(data, base, hooks_only=hooks_only), reuse=False,
            )
            add_draft(draft_obj)
            update("正文已微调，可按需复查", phase="write_draft", percent=100)
            _save_progress(result)
            return {"book_recreation": result}

        if stage == "write_draft" and not quick_tune:
            if previous.get("draft_review", {}).get("blocked") and not reuse_outline:
                draft_input.update(repair=previous["draft_review"], previous_draft=previous["draft"])
            draft_obj = await step("write_draft", 35, "正在重构文案…", write_system,
                                   draft_input, lambda data: book_recreation.parse_draft(data, require_subtitles=True),
                                   reuse=not regenerate)
            if target and not target["min_chars"] <= book_recreation.draft_length(draft_obj) <= target["max_chars"]:
                draft_input.update(previous_draft=draft_obj, length_feedback={"actual_chars": book_recreation.draft_length(draft_obj),
                                    **target})
                draft_obj = await step("write_draft", 70, "正在按目标调整篇幅…", write_system,
                                       draft_input, lambda data: book_recreation.parse_draft(data, require_subtitles=True),
                                       reuse=not regenerate)
                if not target["min_chars"] <= book_recreation.draft_length(draft_obj) <= target["max_chars"]:
                    raise ValueError(f"候选为 {book_recreation.draft_length(draft_obj)} 字，未达到目标范围 "
                                     f"{target['min_chars']}–{target['max_chars']} 字。请重试或调整目标篇幅。")
            add_draft(draft_obj)
            update("候选已生成，等待成稿复查", phase="write_draft", percent=100)
            _save_progress(result)
            return {"book_recreation": result}

        if quick_tune and patch_mode == "targeted_fixes":
            prev_draft = previous["draft"]
            work_items = structured_fix_items
            draft_obj, local_applied, remaining_items = book_recreation.apply_local_draft_fixes(prev_draft, work_items)
            if remaining_items:
                patch_payload = book_recreation.build_targeted_patch_payload(draft_obj, remaining_items)
                draft_obj = await step(
                    "patch_draft", 55,
                    f"本地已处理 {len(local_applied)} 项，正在用托底模型修订其余 {len(remaining_items)} 项…",
                    book_recreation.PATCH_DRAFT_FIXES + pure_content_notice,
                    patch_payload,
                    lambda data: book_recreation.parse_draft_patch(data, draft_obj),
                    reuse=False,
                )
            else:
                update(f"已由本地规则完成全部 {len(local_applied)} 项修订（0 Token）", phase="patch_draft", percent=80)
            add_draft(draft_obj)
            applied_ids = {item["id"] for item in work_items if item.get("id")}
            review = book_recreation.local_review_after_patch(draft_obj, previous.get("draft_review"), brief, applied_ids)
        else:
            review_input = edited_draft
            if complete_product:
                base = previous["draft"]
                review_input = await step(
                    "write_draft", 45, "正在补写带货结尾…", book_recreation.COMPLETE_PRODUCT + entry_notice,
                    {"ending": base["paragraphs"][-3:]},
                    lambda data: book_recreation.append_product_ending(data, base), reuse=True,
                )
            max_attempts = 1 if draft_only else 2
            for attempt in range(max_attempts):
                draft_obj = (review_input or previous["draft"]) if draft_only else await step(
                    "write_draft", 45 + attempt * 25, "正在换个新角度重写口播稿…" if not attempt else "正在修正候选中的问题…",
                    write_system, draft_input, book_recreation.parse_draft, reuse=not regenerate and not quick_tune,
                )
                add_draft(draft_obj)
                _save_progress(result, task_status="running", publish=update)
                review = await step(
                    "draft_review", 75 + attempt * 15, "正在检查AI味、读音和平台规范…", book_recreation.REVIEW_DRAFT + pure_content_notice + entry_notice,
                    {"source": source, "source_review": source_review, "draft": draft_obj, "mechanical_metrics": result["metrics"]},
                    lambda data: book_recreation.parse_draft_review(data, draft_obj, brief), reuse=not regenerate and not quick_tune,
                )
                if draft_only or not review["blocked"]:
                    break
                draft_input = {**draft_input, "repair": review, "previous_draft": draft_obj}

        result["draft_review"] = review
        update("候选仍有待处理问题" if review["blocked"] else "二创稿已复查，等待采用", phase="draft_review", percent=100)
        response = {"book_recreation": result}
        if not review["blocked"]:
            response["copy_candidate"] = {
                "role": "book_recreation",
                "source_mode": source_mode,
                "input_signature": signature,
                "content_signature": content_sig,
            }
        _save_progress(result)
        return response

    record = tasks.submit("book_recreation", work, project_id=pid, operation=mode, initial_message="正在准备图书二创…")
    task_ref[0] = record["id"]
    if copy_library.is_copy_document(pid):
        prev_prog = store.setting(f"{copy_library.PROGRESS}:{pid}", None) or copy_library.default_progress()
        old_tid = str(prev_prog.get("task_id") or "")
        if not prev_prog.get("last_succeeded_task_id") and old_tid:
            old_rec = tasks.get(old_tid)
            if old_rec and old_rec.get("project_id") == pid and old_rec.get("status") == "succeeded":
                prev_prog["last_succeeded_task_id"] = old_tid
        prev_prog["overall_status"] = "running"
        prev_prog["overall_label"] = copy_library.PLAIN_STATUS_LABELS["running"]
        prev_prog["task_id"] = record["id"]
        store.set_setting(f"{copy_library.PROGRESS}:{pid}", prev_prog)
    return _task_submission(record)


@app.post("/api/projects/{pid}/copy/apply")
def api_apply_copy_candidate(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    force_adopt = payload.get("force_adopt") is True
    record = tasks.get(str(payload.get("task_id") or ""))
    valid_record = record if (record and record.get("project_id") == pid and record.get("status") == "succeeded") else None
    candidate = (valid_record.get("result") or {}).get("copy_candidate") if valid_record else None
    report = (valid_record.get("result") or {}).get("book_recreation") if valid_record else None
    if report is None and copy_library.is_copy_document(pid):
        persisted = store.setting(f"{copy_library.LATEST_REPORT}:{pid}", None)
        if isinstance(persisted, dict):
            report = persisted
    if (candidate and candidate.get("role") == "book_recreation") or (
        isinstance(report, dict) and report.get("draft") and (force_adopt or report.get("draft_review"))
    ):
        source_mode = (candidate or {}).get("source_mode") or report.get("source_mode") or "original"
        draft = report["draft"]
        active_review = report.get("draft_review") or {}
        if isinstance(payload.get("variant_index"), int) and report.get("variants"):
            v_idx = payload["variant_index"]
            if not 0 <= v_idx < len(report["variants"]):
                raise HTTPException(status_code=400, detail="请选择有效的赛马版本")
            draft = report["variants"][v_idx]["draft"]
            active_review = report["variants"][v_idx]["draft_review"]
        elif isinstance(payload.get("episode_index"), int) and report.get("episodes"):
            e_idx = payload["episode_index"]
            if not 0 <= e_idx < len(report["episodes"]):
                raise HTTPException(status_code=400, detail="请选择有效的分集")
            draft = report["episodes"][e_idx]["draft"]
            active_review = report["episodes"][e_idx]["draft_review"]
        if not candidate and not force_adopt and active_review.get("blocked"):
            raise HTTPException(status_code=409, detail="当前成稿体检仍有待处理风险，请先修订或在前端确认强行采用")
        hook_index = payload.get("hook_index", 0)
        if type(hook_index) is not int or not 0 <= hook_index < len(draft["hooks"]):
            raise HTTPException(status_code=400, detail="请选择已复查的开头")
        brief = book_recreation.normalize_brief(store.setting("studio_book_recreation:" + pid, {}))
        try:
            model = _get_project_llm_profile(project, role="copy")
        except ValueError:
            model = {"id": "", "model": "", "provider": "", "reasoning_effort": ""}
        signature = book_recreation.input_signature(project, source_mode, brief, model)
        content_sig = book_recreation.content_signature(project, source_mode, brief)
        source = report.get("reference_text", book_recreation.source_text(project, source_mode))
        if candidate and candidate.get("content_signature"):
            sig_mismatch = candidate.get("content_signature") != content_sig
        else:
            sig_mismatch = bool(candidate and candidate.get("input_signature") != signature)
        if not force_adopt and (
            active_review.get("blocked")
            or (
                sig_mismatch
                and not (
                    valid_record
                    and book_recreation.can_resume_adopted(
                        project,
                        valid_record,
                        report,
                        source,
                        signature,
                        allow_legacy=True,
                        content_sig=content_sig,
                    )
                )
            )
        ):
            raise HTTPException(status_code=409, detail="稿件或商品资料已变更，请重新生成候选")
        if payload.get("updated") != project.updated:
            raise bridge.ProjectConflict()
        revised = "\n\n".join([draft["hooks"][hook_index], *draft["paragraphs"]])
        if revised != project.working_text:
            project.voice_script = ""
        project.working_text = revised
        book = book_recreation.detected_book_info(report, project.book_name.strip())
        project.book_name = project.book_name.strip() or book["book_name"]
        if project.book_name:
            project.book_author = project.book_author.strip() or brief.get("author") or book["author"]
        if draft.get("video_description"):
            project.video_description = draft["video_description"]
            project.video_tags = draft.get("video_tags") or []
        project.pronunciation_map = extract_pronunciation_map(
            draft.get("voice_notes"), revised, getattr(project, "pronunciation_map", None),
        )
        candidate_voice = str(payload.get("voice_script") or "").strip()
        if not candidate_voice:
            draft_voice = str(draft.get("voice_script") or "").strip()
            v_hook = draft.get("voice_script_hook_index")
            v_hash = str(draft.get("voice_script_source_hash") or "").strip()
            hook_matches = (v_hook is None and hook_index == 0) or (v_hook == hook_index)
            hash_matches = (not v_hash) or (v_hash == digest(revised))
            if draft_voice and hook_matches and hash_matches:
                candidate_voice = draft_voice
        if candidate_voice:
            project.voice_script = candidate_voice
        applied_tid = (valid_record or {}).get("id") or str(report.get("task_id") or payload.get("task_id") or "")
        project.rewrite_report = {"mode": "book_recreation", "task_id": applied_tid, "hook_index": hook_index,
                                  "version": report.get("version", book_recreation.VERSION),
                                  "flags": _copy_review_flags(source, revised, project.book_name),
                                  "adopted_signature": book_recreation.input_signature(project, source_mode, brief, model),
                                  "adopted_content_signature": book_recreation.content_signature(project, source_mode, brief)}
        project.rewrite_input_hash = digest(source)
        project.rewrite_output_hash = digest(revised)
        if payload.get("apply_cover_titles", True) is True:
            copy_library.apply_cover_titles_to_project(
                store,
                project,
                payload.get("cover_main_title"),
                payload.get("cover_sub_title"),
                visual_prompt=payload.get("cover_visual_prompt") or draft.get("cover_scene") or "",
            )
        if copy_library.is_copy_document(pid):
            project._pending_studio_settings = {
                **getattr(project, "_pending_studio_settings", {}),
                copy_library.PROGRESS: copy_library.materialize_progress(
                    report, task_id=applied_tid, adopted=True, updated=now(),
                ),
            }
        project.touch()
        store.save(project, preserve_conflict=False)
        return {"project": _project_payload(project)}
    if not candidate or candidate.get("role") not in ("review", "rewrite", "preflight", "clean", "targeted_revise"):
        raise HTTPException(status_code=409, detail="找不到可采纳的文案候选，请重新生成")
    try:
        _, _, signature = _copy_request(project, candidate["role"], candidate.get("source_mode", "original"), candidate.get("prompt_id", ""))
    except (KeyError, ValueError):
        signature = None
    if not signature or candidate.get("input_signature") != signature:
        raise HTTPException(status_code=409, detail="文案、赛道、书名、人物名或提示词已变化，请重新生成候选")
    if candidate["role"] == "clean":
        info = dict(project.intake_info)
        if not info.get("raw_source_backup") and project.original_text.strip():
            info["raw_source_backup"] = project.original_text
            project.intake_info = info
        project.original_text = candidate["after"]
    else:
        preserve_paragraph_budget(project, candidate["before"], candidate["after"])
        if candidate["after"] != project.working_text:
            project.voice_script = ""
        project.working_text = candidate["after"]
        if candidate["role"] in ("rewrite", "targeted_revise"):
            project.rewrite_input_hash = digest(candidate["before"])
            project.rewrite_output_hash = digest(candidate["after"])
            project.rewrite_report = {
                "mode": "manual_adoption",
                "flags": candidate.get("flags") or [],
                "round_trace": candidate.get("round_trace") or [],
                "overlap_report": candidate.get("overlap_report") or {},
            }
        elif candidate["role"] == "preflight":
            project.preflight_input_hash = digest(candidate["before"])
            project.preflight_output_hash = digest(candidate["after"])
            project.preflight_report = candidate.get("preflight_report") or {}
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


@app.post("/api/projects/{pid}/copy/select-candidate")
def api_select_copy_candidate(pid: str, payload: dict[str, Any] = Body(...)):
    """Change the opening or cover titles of the current production project."""
    project = _load_project_or_404(pid)
    if payload.get("updated") is not None and payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    links = copy_library.linked_state(store.setting(f"{copy_library.LINKS}:{pid}", {}))
    doc_id = (links.get("active") or {}).get("document_id") or (links.get("documents") or [None])[-1]
    hook_index = payload.get("hook_index")
    working = project.working_text
    if hook_index is not None:
        if not doc_id or payload.get("document_id") != doc_id:
            raise bridge.ProjectConflict()
        report = store.setting(f"{copy_library.LATEST_REPORT}:{doc_id}", None)
        draft = report.get("draft") if isinstance(report, dict) else None
        hooks = draft.get("hooks") or [] if isinstance(draft, dict) else []
        if type(hook_index) is not int or not 0 <= hook_index < len(hooks):
            raise HTTPException(status_code=400, detail="该切口已不可用，请刷新后再选")
        next_hook = hooks[hook_index].strip()
        if payload.get("hook_text") != next_hook:
            raise bridge.ProjectConflict()
        if not working.strip():
            working = "\n\n".join([next_hook, *(draft.get("paragraphs") or [])])
        else:
            opening, *rest = re.split(r"(\r?\n[ \t]*\r?\n)", working.lstrip(), maxsplit=1)
            if opening.strip() in {hook.strip() for hook in hooks}:
                working = next_hook + "".join(rest)
            elif payload.get("allow_prepend") is True:
                working = next_hook + "\n\n" + working
            else:
                raise HTTPException(status_code=409, detail="当前开头已改动，请重新选择切口")
        if working != project.working_text:
            if project.shots and not project.storyboard_text_hash:
                project.storyboard_text_hash = digest(project.working_text)
            project.voice_script = ""
            project.working_text = working
            project.rewrite_report = {**(project.rewrite_report or {}), "hook_index": hook_index}
            project._pending_studio_settings = {"studio_copy_review": {}}
    cm = payload.get("cover_main_title")
    cs = payload.get("cover_sub_title")
    if cm is not None or cs is not None:
        copy_library.apply_cover_titles_to_project(
            store, project, cm or "", cs or "",
            replace_subtitle=cs is not None,
        )
        if payload.get("update_project_title") and str(cm or "").strip():
            project.title = str(cm).strip()[:80]
            project.auto_title = False
    project.touch()
    store.save(project, preserve_conflict=False)
    if payload.get("update_project_title") and str(cm or "").strip():
        _ensure_dated_project_dir(project)
    return {"project": _project_payload(project)}


def _patch_cover_titles_in_report(
    report: dict[str, Any] | None,
    parsed: dict[str, list[str]],
    *,
    variant_index: int | None = None,
    episode_index: int | None = None,
    append: bool = True,
) -> tuple[bool, list[str], list[str]]:
    if not isinstance(report, dict):
        return False, list(parsed["titles"]), list(parsed["cover_subtitles"])
    target = None
    if isinstance(variant_index, int) and isinstance(report.get("variants"), list) and 0 <= variant_index < len(report["variants"]):
        target = report["variants"][variant_index].get("draft")
    elif isinstance(episode_index, int) and isinstance(report.get("episodes"), list) and 0 <= episode_index < len(report["episodes"]):
        target = report["episodes"][episode_index].get("draft")
    elif isinstance(report.get("draft"), dict):
        target = report["draft"]
    if not isinstance(target, dict):
        return False, list(parsed["titles"]), list(parsed["cover_subtitles"])
    if not append:
        target["titles"] = list(parsed["titles"])
        target["cover_subtitles"] = list(parsed["cover_subtitles"])
        return True, target["titles"], target["cover_subtitles"]

    existing_titles = list(target.get("titles") or [])
    existing_subs = list(target.get("cover_subtitles") or [])
    while len(existing_subs) < len(existing_titles):
        existing_subs.append("")
    seen = {str(t).strip() for t in existing_titles if str(t).strip()}
    for t, s in zip(parsed["titles"], parsed["cover_subtitles"]):
        clean_t = str(t).strip()
        if clean_t and clean_t not in seen:
            seen.add(clean_t)
            existing_titles.append(t)
            existing_subs.append(s)
    target["titles"] = existing_titles
    target["cover_subtitles"] = existing_subs
    return True, existing_titles, existing_subs


@app.post("/api/projects/{pid}/copy/regenerate-cover-titles")
async def api_regenerate_cover_titles(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    task_id = str(payload.get("task_id") or "")
    v_idx = payload.get("variant_index") if isinstance(payload.get("variant_index"), int) else None
    e_idx = payload.get("episode_index") if isinstance(payload.get("episode_index"), int) else None
    text = str(payload.get("text") or "").strip()
    if not text:
        text = str(project.working_text or project.original_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先生成或填写成稿正文再重新生成封面标题")
    try:
        cfg = _get_project_llm_profile(project, role="copy")
        review_cfg = _recreation_stage_profile(project, "recreation_review", cfg)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    prev_titles = payload.get("previous_titles")
    if not isinstance(prev_titles, list):
        prev_titles = []
    append = payload.get("append", True) is not False
    user_payload = {
        "book_name": project.book_name,
        "category": project.category,
        "previous_titles": [str(t).strip() for t in prev_titles if str(t).strip()][:18],
        "draft_text": text[:6000],
    }

    async def generate(token, update):
        update("正在生成封面标题…", phase="cover_titles", percent=15)
        api = API(store, review_cfg, token)
        raw = await _limited(
            "text", api.llm, book_recreation.REGENERATE_COVER_TITLES,
            json.dumps(user_payload, ensure_ascii=False), f"{pid}/book-recreation/cover-titles",
        )
        parsed = book_recreation.parse_cover_titles(
            book_recreation.parse_object(raw, getattr(api, "llm_finish_reason", None))
        )
        token.check()
        merged_holder: dict[str, list[str]] = {
            "titles": list(parsed["titles"]),
            "cover_subtitles": list(parsed["cover_subtitles"]),
        }

        def apply(latest):
            if (latest.original_text, latest.working_text) != (project.original_text, project.working_text):
                raise ValueError("文稿已变更，请重新生成封面标题")
            if copy_library.is_copy_document(pid):
                report = store.setting(f"{copy_library.LATEST_REPORT}:{pid}", None)
                if task_id and isinstance(report, dict) and report.get("task_id") not in (None, "", task_id):
                    raise ValueError("二创稿已更新，请重新生成本稿的封面标题")
                if not isinstance(report, dict) and task_id:
                    record = tasks.get(task_id)
                    if record and record.get("project_id") == pid:
                        raw_report = (record.get("result") or {}).get("book_recreation")
                        if isinstance(raw_report, dict):
                            report = {**copy.deepcopy(raw_report), "task_id": task_id}
                patched_ok, merged_t, merged_s = _patch_cover_titles_in_report(
                    report, parsed, variant_index=v_idx, episode_index=e_idx, append=append,
                )
                if patched_ok:
                    latest._pending_studio_settings = {copy_library.LATEST_REPORT: report}
                    merged_holder["titles"] = merged_t
                    merged_holder["cover_subtitles"] = merged_s
            if not (append and str((latest.intake_info or {}).get("cover_main_title") or "").strip()):
                latest.intake_info = {
                    **latest.intake_info, "cover_main_title": parsed["titles"][0],
                    "cover_sub_title": (parsed.get("cover_subtitles") or [""])[0],
                }

        _save_scoped_result(pid, apply)
        update("封面标题已更新", phase="cover_titles", percent=100)
        return {
            **parsed,
            "merged_titles": merged_holder["titles"],
            "merged_cover_subtitles": merged_holder["cover_subtitles"],
        }

    if payload.get("background") is True:
        signature = digest([task_id, v_idx, e_idx, user_payload])
        record = tasks.submit("book_cover_titles", generate, project_id=pid, operation=signature,
                              initial_message="等待生成封面标题…")
        return _task_submission(record)
    try:
        return await generate(bridge.CancelToken(), lambda *_args, **_kwargs: None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"封面标题生成失败：{exc}") from exc


def _patch_voice_script_in_report(
    report: dict[str, Any] | None,
    voice_script: str,
    notes: list[str],
    *,
    variant_index: int | None = None,
    episode_index: int | None = None,
    hook_index: int | None = None,
    source_hash: str = "",
) -> bool:
    if not isinstance(report, dict) or not voice_script:
        return False
    target_draft = None
    if variant_index is not None and isinstance(report.get("variants"), list) and 0 <= variant_index < len(report["variants"]):
        target_draft = report["variants"][variant_index].get("draft")
    elif episode_index is not None and isinstance(report.get("episodes"), list) and 0 <= episode_index < len(report["episodes"]):
        target_draft = report["episodes"][episode_index].get("draft")
    if target_draft is None:
        target_draft = report.get("draft")
    if not isinstance(target_draft, dict):
        return False
    target_draft["voice_script"] = voice_script
    target_draft["voice_script_notes"] = notes
    if hook_index is not None:
        target_draft["voice_script_hook_index"] = hook_index
    if source_hash:
        target_draft["voice_script_source_hash"] = source_hash
    return True


@app.post("/api/projects/{pid}/copy/regenerate-voice-script")
async def api_regenerate_voice_script(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    task_id = str(payload.get("task_id") or "")
    v_idx = payload.get("variant_index") if isinstance(payload.get("variant_index"), int) else None
    e_idx = payload.get("episode_index") if isinstance(payload.get("episode_index"), int) else None
    hook_idx = payload.get("hook_index") if isinstance(payload.get("hook_index"), int) else 0
    text = str(payload.get("text") or "").strip()
    if not text:
        text = str(project.working_text or project.original_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先生成或填写成稿正文再生成配音版")
    source_hash = digest(text)
    instruction = str(payload.get("instruction") or "").strip()
    if len(instruction) > 500:
        raise HTTPException(status_code=400, detail="配音调整说明不能超过 500 字")
    voice_notes = payload.get("voice_notes")
    if not isinstance(voice_notes, list):
        voice_notes = []
    try:
        routine_cfg = _get_routine_llm_profile(project)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    user_payload = {
        "draft_text": text[:10000],
        "instruction": instruction,
        "voice_notes": [str(item).strip() for item in voice_notes if str(item).strip()][:20],
    }

    async def generate(token, update):
        update("正在使用托底模型生成配音版…", phase="voice_script", percent=20)
        api = API(store, routine_cfg, token)
        raw = await _limited(
            "text", api.llm, book_recreation.REWRITE_VOICE_SCRIPT,
            json.dumps(user_payload, ensure_ascii=False), f"{pid}/book-recreation/voice-script",
        )
        parsed = book_recreation.parse_voice_script(
            book_recreation.parse_object(raw, getattr(api, "llm_finish_reason", None))
        )
        token.check()
        voice_script = normalize_tts_text(parsed["voice_script"])
        notes = parsed["notes"]

        def apply(latest):
            latest.voice_script = voice_script
            if copy_library.is_copy_document(pid):
                report = store.setting(f"{copy_library.LATEST_REPORT}:{pid}", None)
                if task_id and isinstance(report, dict) and report.get("task_id") not in (None, "", task_id):
                    return
                if not isinstance(report, dict) and task_id:
                    record = tasks.get(task_id)
                    if record and record.get("project_id") == pid:
                        raw_report = (record.get("result") or {}).get("book_recreation")
                        if isinstance(raw_report, dict):
                            report = {**copy.deepcopy(raw_report), "task_id": task_id}
                if _patch_voice_script_in_report(
                    report, voice_script, notes, variant_index=v_idx, episode_index=e_idx,
                    hook_index=hook_idx, source_hash=source_hash,
                ):
                    latest._pending_studio_settings = {copy_library.LATEST_REPORT: report}

        _save_scoped_result(pid, apply)
        update("配音版已生成", phase="voice_script", percent=100)
        return {"voice_script": voice_script, "notes": notes, "hook_index": hook_idx, "source_hash": source_hash}

    if payload.get("background") is True:
        signature = digest([task_id, v_idx, e_idx, user_payload])
        record = tasks.submit(
            "book_voice_script", generate, project_id=pid, operation=signature,
            initial_message="等待生成配音版…",
        )
        return _task_submission(record)
    try:
        return await generate(bridge.CancelToken(), lambda *_args, **_kwargs: None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"配音版生成失败：{exc}") from exc


def _copy_text_for_review(project: Project, override: Any = None) -> str:
    return str(override or project.working_text or project.original_text or "").strip()


@app.post("/api/projects/{pid}/copy/confirm")
def api_confirm_copy(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    text = _copy_text_for_review(project)
    if not text:
        raise HTTPException(status_code=400, detail="请先填写口播文案")
    similarity = payload.get("similarity")
    if similarity is not None and (type(similarity) not in (float, int) or not 0 <= similarity <= 100):
        raise HTTPException(status_code=400, detail="相似度须为 0 至 100 的百分数")
    wenpp = _wenpp_state_for_project(project)
    if _copy_strict_wenpp_gate_enabled():
        if not _wenpp_passed(wenpp):
            raise HTTPException(status_code=409, detail="已开启文PP <10% 强门禁：请先对当前口播稿完成文PP检测并达到 <10%")
    if similarity is None and wenpp and not wenpp.get("stale") and wenpp.get("similarity") is not None:
        similarity = wenpp.get("similarity")
    info = project.intake_info if isinstance(project.intake_info, dict) else {}
    cm = payload.get("cover_main_title") or info.get("cover_main_title") or ""
    cs = payload.get("cover_sub_title") or info.get("cover_sub_title") or ""
    if copy_library.apply_cover_titles_to_project(
        store, project, cm, cs,
    ):
        project.touch()
        store.save(project, preserve_conflict=False)
    store.save_copy_review(project, text, similarity)
    return {"project": _project_payload(project)}


def _split_source_signature(project: Project) -> str:
    image_fields = {*IMAGE_RESULT_FIELDS, "image_candidate", "status"}
    return digest([
        project.working_text, project.original_text,
        project.split_mode, project.storyboard_mode, project.storyboard_text_hash, project.paragraph_budget,
        project.storyboard_shot_min_chars, project.storyboard_shot_max_chars,
        [{field: value for field, value in vars(shot).items() if field not in image_fields}
         for shot in project.shots],
    ])


@app.post("/api/projects/{pid}/split")
@app.post("/api/projects/{pid}/shots/split", name="api_project_shots_split")
@queue_dispatch.operation("split", "force max_shots min_shots mode regenerate text")
async def api_project_split(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    initial_text = _copy_text_for_review(initial)
    mode = str(payload.get("mode") or "ai").strip()
    if mode not in ("ai", "paragraph", "natural"):
        raise HTTPException(status_code=400, detail="请选择有效的拆镜方式")
    regenerate = payload.get("regenerate") is True
    reuse_outline = payload.get("reuse_outline") is True
    raw_min = payload.get("min_shots")
    raw_max = payload.get("max_shots")
    if mode == "ai" and "min_shots" not in payload and "max_shots" not in payload:
        defaults = store.read_settings("storyboard_min_shots", "storyboard_max_shots")
        raw_min = defaults.get("storyboard_min_shots")
        raw_max = defaults.get("storyboard_max_shots")
    min_shots = _integer_setting(raw_min, "最少镜数（min_shots）", 100) if raw_min not in (None, "") else 0
    max_shots = _integer_setting(raw_max, "最多镜数（max_shots）", 100) if raw_max not in (None, "") else None
    if max_shots is not None and min_shots > max_shots:
        raise HTTPException(status_code=400, detail="最少镜数不能大于最多镜数")
    requested = _copy_text_for_review(initial, payload.get("text"))
    if requested and not store.copy_review(pid, requested):
        raise HTTPException(status_code=409, detail="请先确认当前口播稿，再开始拆分分镜")
    if strict_wenpp := _copy_strict_wenpp_gate_enabled():
        wenpp = _wenpp_state_for_project(initial)
        if requested != initial_text or not _wenpp_passed(wenpp):
            raise HTTPException(status_code=409, detail="已开启文PP <10% 强门禁：当前口播稿需先通过文PP检测（相似度 <10%）才能拆镜")

    async def work(token, update):
        proj = _load_project_or_404(pid)
        replacing = bool(proj.shots)
        source_signature = _split_source_signature(proj)
        text = _copy_text_for_review(proj, payload.get("text"))
        if _copy_text_for_review(proj) != initial_text or not store.copy_review(pid, text):
            raise ValueError("口播稿已修改，请确认后重新提交拆分")
        if strict_wenpp and not _wenpp_passed(_wenpp_state_for_project(proj)):
            raise ValueError("原文或口播稿已修改，请重新检测后再拆分")
        if not text:
            raise ValueError("请先输入文案后再分镜")
        if text != proj.working_text:
            proj.voice_script = ""
        proj.working_text = text

        def finish(minimum=0, issues=()):
            token.check()
            warnings = list(issues)
            if minimum and len(proj.shots) < minimum:
                warnings.append(f"实际 {len(proj.shots)} 镜，少于设定的 {minimum} 镜")
            warning = "；".join(warnings)
            if replacing or warning:
                update("分镜方案已生成，等待确认应用", percent=100)
                return {"split_candidate": proj.snapshot(), "split_source_signature": source_signature,
                        "shot_count": len(proj.shots), "warning": warning}
            latest = _save_scoped_result(pid, lambda current: _apply_new_storyboard(current, proj, source_signature))
            return {"project": _project_payload(latest), "shot_count": len(proj.shots)}

        if mode in ("paragraph", "natural"):
            update("正在按段落拆分分镜…", stage=0, percent=40)
            proj.split_mode = "paragraph"
            if mode == "natural":
                proj.shots = book_recreation.split_natural_paragraphs(text)
                proj.storyboard_mode = NATURAL_PARAGRAPH_MODE
                proj.paragraph_budget = {}
            else:
                lock_paragraph_budget(proj)
                proj.shots = split_economy_paragraphs(proj)
                proj.storyboard_mode = ECONOMY_MODE
            proj.storyboard_text_hash = digest(proj.working_text)
            update(f"按段落分镜完成，共 {len(proj.shots)} 镜", stage=1, percent=100)
            return finish()

        cfg = _get_project_llm_profile(proj, role="storyboard")
        automatic = not min_shots and max_shots is None
        char_range = (proj.storyboard_shot_min_chars, proj.storyboard_shot_max_chars) if proj.storyboard_shot_min_chars else None
        policy = storyboard_policy_for_text(text, compact=automatic, char_range=char_range)
        chars_rule = policy.chars_rule
        if max_shots is not None:
            range_min = min_shots or 1
            chars_rule += f" 全片总分镜数请严格控制在 {range_min}～{max_shots} 镜之间（不超过 {max_shots} 镜）。"
        elif min_shots > 0:
            chars_rule += f" 全片总分镜数请不少于 {min_shots} 镜。"
        system = prompts.get(13, CHARS_RULE=chars_rule, RHYTHM_RULE=policy.rhythm_rule)
        if automatic:
            system += (
                f"\n\n【自动镜数规则】全片目标 {policy.min_shots}～{policy.max_shots} 镜。"
                "同一画面中可以合并超过三句，以本规则为准。"
            )

        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=45))
        sb_cache = None if regenerate else cached_storyboard(store, cfg, system, text, proj.id)
        if sb_cache:
            bridge.record_cache_hit("storyboard", cfg)
            shots = sb_cache[0]
        else:
            range_desc = f"{min_shots or policy.min_shots}～{max_shots or policy.max_shots}"
            update(f"正在 AI 拆分分镜（目标 {range_desc} 镜）…", stage=0, percent=25)
            raw = await _limited(
                "text", structured_llm,
                api,
                cfg,
                system + STORYBOARD_OUTPUT_CONTRACT,
                storyboard_request_payload(text),
                proj.id,
                storyboard_id_response_format(cfg),
            )
            shots = parse_storyboard(raw, text, getattr(api, "llm_finish_reason", None), boundary_ids_only=True)

        shots = _normalize_ai_storyboard(shots, text, compact=automatic, char_range=char_range)
        limit = policy.max_shots if automatic else max_shots
        if limit:
            shots = _clamp_shots_to_range(shots, limit, max_chars=policy.max_shot_chars,
                                          keep_opening=policy.keep_opening)
        if "".join(text[shot.source_range[0]:shot.source_range[1]] for shot in shots) != text:
            raise ValueError("分镜位置无法完整对应定稿，未采用本次结果")
        issues = []
        if limit and len(shots) > limit:
            issues.append(f"实际 {len(shots)} 镜，无法在保留首句规则和单镜上限时合并到 {limit} 镜")
        long_shots = [str(index) for index, shot in enumerate(shots, 1) if content_char_count(shot.text) > policy.max_shot_chars]
        if long_shots:
            issues.append(f"第 {'、'.join(long_shots)} 镜超过 {policy.max_shot_chars} 字，请确认")
        for shot in shots:
            shot.text = clean_storyboard_narration(shot.text)
        if sb_cache:
            update("已复用上次匹配的 AI 分镜结果", stage=0, percent=65)
        proj.shots = shots
        proj.split_mode = "ai"
        proj.storyboard_mode = "ai"
        proj.storyboard_text_hash = digest(proj.working_text)
        update(f"AI 分镜完成，共 {len(shots)} 镜", stage=2, percent=100)
        return finish(min_shots, issues)

    rec = tasks.submit("split", work, project_id=pid, initial_message="正在拆分分镜…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/shots/apply-split")
def api_apply_split(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _load_project_or_404(pid)
    task = tasks.get(str(payload.get("task_id") or ""))
    candidate = (task.get("result") or {}).get("split_candidate") if task and task["status"] == "succeeded" else None
    if not candidate or candidate.get("id") != pid:
        raise HTTPException(status_code=404, detail="找不到本项目的待应用分镜")
    planned = Project.from_dict(candidate)
    source_signature = task["result"].get("split_source_signature")
    project = _save_scoped_result(
        pid, lambda current: _apply_new_storyboard(current, planned, source_signature, candidate.get("updated")),
    )
    return {"project": _project_payload(project)}


def _apply_new_storyboard(project, planned, source_signature, legacy_updated=None):
    if source_signature:
        if _split_source_signature(project) != source_signature:
            raise bridge.ProjectConflict()
    elif project.updated != legacy_updated:
        raise bridge.ProjectConflict()
    for field in ("working_text", "shots", "split_mode", "storyboard_mode", "storyboard_text_hash", "paragraph_budget"):
        setattr(project, field, getattr(planned, field))
    project.touch()


def _video_title_text(project):
    return project.working_text.strip() or project.original_text.strip()


def _video_title_signature(project):
    return digest([_video_title_text(project), project.hook_title, project.person_name,
                   project.title_template_version, project.title_source_hash])


@app.post("/api/projects/{pid}/video-titles")
@queue_dispatch.operation("video_titles")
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
            system = TITLE_SYSTEM_PROMPT + TITLE_OUTPUT_CONTRACT
            feedback = ""
            for attempt in range(3):
                token.check()
                raw = await _limited("text", structured_llm, api, cfg, system + feedback, text, scope,
                                     title_response_format(cfg))
                try:
                    titles = parse_titles(raw, getattr(api, "llm_finish_reason", None))
                    break
                except ValueError as exc:
                    if attempt == 2:
                        raise
                    feedback = f"\n上次输出未能采用：{exc}。请按指定结构完整重写。"
                    update(f"标题格式需修正，正在第 {attempt + 2} 次生成…", percent=50 + 15 * attempt)
        token.check()
        return {"title_candidate": {**titles, "input_signature": signature}}

    rec = tasks.submit("video_titles", work, project_id=pid, operation=signature,
                       initial_message="正在生成视频标题候选…")
    return _task_submission(rec)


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


async def _prepare_image_prompts(project, indices, token, update, *, narration=None, reuse=True):
    if not indices:
        return
    cfg = _get_project_llm_profile(project, role="storyboard")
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
            raw = await _limited("text", structured_llm, api, cfg, system + IMAGE_OUTPUT_CONTRACT, request,
                                       project.id, image_prompts_response_format(cfg, len(shots)))
            values = parse_image_prompts(raw, captions)
        token.check()

        def apply(latest):
            _require_storyboard(latest)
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
@app.post("/api/projects/{pid}/shots/prompts", name="api_project_shots_prompts")
@queue_dispatch.operation("prompts", "narration shot_index shot_ref")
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
    return _task_submission(rec)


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


GENERATION_DEFAULTS = {"text": 2, "image": 2, "tts": 1}
MAX_GENERATION_CONCURRENCY = 8
_generation_queues = WeakKeyDictionary()


def _integer_setting(value, label, maximum):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]+", str(value)) or not 1 <= int(value) <= maximum:
        raise HTTPException(status_code=400, detail=f"{label}须为 1～{maximum} 的整数")
    return int(value)


def _requested_concurrency(payload):
    value = payload.get("concurrency")
    if value is not None:
        return _integer_setting(value, "并发数", MAX_GENERATION_CONCURRENCY)
    return MAX_GENERATION_CONCURRENCY


def _generation_limit(kind, settings=None):
    key = f"{kind}_concurrency"
    default = GENERATION_DEFAULTS[kind]
    return int(store.setting(key, default) if settings is None else settings.get(key, default))


async def _limited(kind, call, *args, **kwargs):
    loop = asyncio.get_running_loop()
    queues = _generation_queues.setdefault(loop, {})
    slots = queues.setdefault(kind, FairSlots())
    record = bridge.active_task.get()
    group = (record.get("project_id") or record["id"]) if record else uid()
    limit = (lambda: _generation_limit(kind)) if kind in GENERATION_DEFAULTS else (lambda: 1)
    resuming = bool(record and record.get("resume_attempt"))
    if resuming:
        attempt = store.attempt_by_id(record["resume_attempt"])
        if (record.get("resume_consumed") or kind != "image" or len(args) < 6
                or not attempt or args[5] != attempt["scope"]):
            raise Uncertain("恢复任务只能查询已保存的原请求")
        record["resume_consumed"] = True
        kwargs["resume"] = attempt
        kwargs["force"] = False
    for retry in range(3):
        waiting = True
        tasks.resource_wait(1)
        try:
            async with slots.acquire(group, limit, tasks.current_cancel_check):
                tasks.resource_wait(-1)
                waiting = False
                tasks.mark_side_effect()
                return await call(*args, **kwargs)
        except Uncertain:
            if record and record.get("durable"):
                record["outcome_unknown"] = True
                tasks.queue.save_task(record)
            raise
        except ValueError as error:
            if getattr(error, "failure_kind", "") == "unresolved_uncertain" and record and record.get("durable"):
                record["outcome_unknown"] = True
                if attempt_id := getattr(error, "attempt_id", ""):
                    record["blocking_attempt"] = attempt_id
                tasks.queue.save_task(record)
                raise
            direct_text = kind == "text" and getattr(call, "__name__", "") in {"llm", "request"}
            rejected = getattr(error, "status", 0) == 429 and (
                direct_text or getattr(error, "request_submitted", None) is False
            )
            if resuming or not rejected or retry == 2:
                raise
        finally:
            if waiting:
                tasks.resource_wait(-1)
        await asyncio.sleep(2 ** retry)


@app.post("/api/projects/{pid}/images")
@app.post("/api/projects/{pid}/shots/batch-images", name="api_project_shots_batch_images")
@queue_dispatch.operation("images", "concurrency duplicate_policy image_prompt only_missing shot_index shot_ref")
async def api_project_images(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    shot_ref = payload.get("shot_ref", payload.get("shot_index"))
    requested_shot = initial.shots[_resolve_shot_index(initial, str(shot_ref))] if shot_ref is not None else None
    limit = _requested_concurrency(payload)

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
            if (payload.get("only_missing") and idx not in material_plan(proj)["images"]
                    and "image" not in bridge.stale_materials(proj).get(shot.id, ())):
                return {"generated": 0}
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
        request_slots = asyncio.Semaphore(limit)
        errors: list[str] = []
        done_count = 0
        retained = []
        total = len(indices)

        async def gen_one(i: int) -> None:
            nonlocal done_count
            async with request_slots:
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

                def apply(latest, source):
                    try:
                        _require_storyboard(latest)
                    except ValueError as exc:
                        raise bridge.ProjectConflict() from exc
                    target = next((item for item in latest.shots if item.id == shot.id), None)
                    if (target is None or (latest.working_text, latest.storyboard_text_hash) != storyboard_input
                            or bridge.input_fingerprint(target, "image", bridge.material_inputs(latest))
                            != bridge.input_fingerprint(original, "image", inputs)
                            or (target.image, target.image_hash, target.image_history)
                            != (original.image, original.image_hash, original.image_history)):
                        raise bridge.ProjectConflict()
                    _copy_shot_result(target, source, original, IMAGE_RESULT_FIELDS)

                rendered_prompt = shot.prompt
                try:
                    try:
                        info = await _limited(
                            "image", api.image,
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
                            llm_cfg = _get_project_llm_profile(proj, role="storyboard")
                            llm_api = API(store, llm_cfg, token, progress)
                            safe_prompt = await _limited("text", llm_safety_rewrite, llm_api, shot.prompt, f"{proj.id}/{shot.id}/safety")
                        except Exception:
                            safe_prompt = ""
                        if not safe_prompt or safe_prompt.strip() == shot.prompt.strip():
                            safe_prompt = neutralize_for_content_review(shot.prompt)
                            used_deterministic = True
                        try:
                            info = await _limited(
                                "image", api.image,
                                prompts.compose(safe_prompt, style), neg, proj.ratio, proj.resolution,
                                store.project_dir(proj) / "images" / "original", proj.id + "/" + shot.id,
                                reference=shot.reference, force=True,
                            )
                        except ContentReviewRejected:
                            if used_deterministic:
                                raise
                            token.check()
                            safe_prompt = neutralize_for_content_review(safe_prompt)
                            info = await _limited(
                                "image", api.image,
                                prompts.compose(safe_prompt, style), neg, proj.ratio, proj.resolution,
                                store.project_dir(proj) / "images" / "original", proj.id + "/" + shot.id,
                                reference=shot.reference, force=True,
                            )
                        rendered_prompt = safe_prompt
                        info["safety_rewritten"] = True
                    rendered = replace(
                        shot, image=info["path"], image_hash=info["input_hash"], prompt=rendered_prompt,
                        style_snapshot=copy.deepcopy(style), status="图片已完成",
                    )
                    rendered.image_history = [*shot.image_history, {
                        **info,
                        "style_snapshot": copy.deepcopy(style),
                        "prompt": rendered_prompt,
                        "ratio": proj.ratio,
                        "resolution": proj.resolution,
                        "studio_input_hash": bridge.input_fingerprint(rendered, "image", inputs),
                        "image_quality": image_resolution_metadata(rendered.image, proj, rendered),
                    }]
                    proj.shots[i] = rendered
                    if token.event.is_set():
                        bridge.preserve_task_candidate(proj, shot.id)
                        token.check()
                    try:
                        _save_scoped_result(pid, lambda latest: apply(latest, rendered))
                    except bridge.ProjectConflict:
                        if bridge.preserve_task_candidate(proj, shot.id):
                            retained.append(i + 1)
                        else:
                            errors.append(f"第 {i+1} 镜：待采纳素材未登记")
                except bridge.Cancelled:
                    raise
                except Exception as exc:
                    proj.shots[i] = shot
                    token.check()
                    failed = replace(shot, status="生图失败")
                    message = f"第 {i+1} 镜：{exc}"
                    try:
                        _save_scoped_result(pid, lambda latest: apply(latest, failed))
                    except bridge.ProjectConflict:
                        pass
                    except (OSError, sqlite3.Error) as status_error:
                        message += f"（未能保存失败状态：{status_error}）"
                    errors.append(message)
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
            message += f"，{len(errors)} 镜处理失败"
        update(message, stage=2, percent=100, phase="image_write", work=(generated, total, "镜"))
        return {"project": _project_payload(_load_project_or_404(pid)), "errors": errors,
                "generated": generated, "retained": retained}

    operation = requested_shot.id if requested_shot else "batch"
    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("images", work, project_id=pid, lane="images", operation=operation, phase="prepare",
                       initial_message="正在生成分镜图片…", duplicate_policy=dup_policy)
    return _task_submission(rec)


def _copy_upload(file, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("xb") as stream:
        shutil.copyfileobj(file.file, stream)


async def _archive_uploaded_file(file, folder):
    name = Path((file.filename or "audio.mp3").replace("\\", "/")).name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(" .") or "audio.mp3"
    destination = folder / f"{uid()[:10]}_{name}"
    await asyncio.to_thread(_copy_upload, file, destination)
    return destination


@app.post("/api/projects/{pid}/shots/{shot_ref}/upload-image")
async def api_upload_shot_image(
    pid: str, shot_ref: str, file: UploadFile = File(...)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    suffix = Path(file.filename or "upload.png").suffix.lower() or ".png"
    with tempfile.TemporaryDirectory(prefix="bv_up_img_") as td:
        tmp_path = Path(td) / f"upload{suffix}"
        await asyncio.to_thread(_copy_upload, file, tmp_path)
        checksum = await asyncio.to_thread(media_file_digest, tmp_path)
        dest = await asyncio.to_thread(
            managed_copy, tmp_path, store.project_dir(p) / "images" / "imported", kind="image", sha256=checksum,
        )
    shot = p.shots[shot_idx]
    shot.image = dest
    shot.image_hash = checksum
    shot.image_history.append(
        {
            "path": dest,
            "input_hash": shot.image_hash,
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
    staged = tempfile.TemporaryDirectory(prefix="bv_up_aud_")
    tmp_path = Path(staged.name) / f"upload{suffix}"
    try:
        await asyncio.to_thread(_copy_upload, file, tmp_path)
    except BaseException:
        staged.cleanup()
        raise

    async def work(token, update):
        with staged as td:
            token.check()
            update("正在读取音频并测量时长", phase="audio_process")
            checksum = await asyncio.to_thread(media_file_digest, tmp_path)
            audio_source = tmp_path
            if suffix in (".mp4", ".mov", ".mkv", ".avi", ".webm", ".flv", ".m4v"):
                extracted_wav = Path(td) / "extracted.wav"
                from app.media import executable as media_executable, process as media_process
                await asyncio.to_thread(
                    media_process,
                    [
                        media_executable("ffmpeg"),
                        "-y",
                        "-nostdin",
                        "-v",
                        "error",
                        "-i",
                        str(tmp_path),
                        "-map",
                        "0:a:0",
                        "-vn",
                        "-acodec",
                        "pcm_s16le",
                        "-ar",
                        "32000",
                        str(extracted_wav),
                    ],
                )
                audio_source = extracted_wav
            dest = await asyncio.to_thread(
                managed_copy, audio_source, store.project_dir(p) / "audio" / "imported",
                kind="audio", sha256=checksum if audio_source == tmp_path else None,
            )
        token.check()
        dur_us = await asyncio.to_thread(audio_duration, dest)
        token.check()
        shot = p.shots[shot_idx]
        shot.audio = dest
        shot.duration_us = dur_us
        shot.audio_hash = checksum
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
                "input_hash": shot.audio_hash,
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
        return _task_submission(rec)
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
    if kind not in ("image", "audio"):
        raise HTTPException(status_code=400, detail="kind 必须为 image 或 audio")
    matched = bridge.latest_material_entry(getattr(shot, f"{kind}_history"), path)
    if matched is None:
        raise HTTPException(status_code=404, detail="这份素材不在当前镜头的历史中")
    if kind == "image":
        shot.image = path
        shot.image_hash = str(matched.get("input_hash") or "")
        shot.style_snapshot = copy.deepcopy(matched.get("style_snapshot") or {})
        shot.status = "已恢复历史图片"
    else:
        shot.audio = path
        if matched.get("duration_us"):
            shot.duration_us = int(matched["duration_us"])
        else:
            shot.duration_us = audio_duration(path)
        if isinstance(matched.get("subtitles"), list):
            shot.subtitles = copy.deepcopy(matched["subtitles"])
        else:
            shot.subtitles = []
        shot.audio_hash = str(matched.get("input_hash") or "")
        shot.status = "已恢复历史配音"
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


@app.post("/api/projects/{pid}/shots/accept-materials")
def api_accept_all_materials(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    kind = str(payload.get("kind") or "all")
    if kind not in ("all", "image", "audio"):
        raise HTTPException(status_code=400, detail="素材类型无效")
    bridge.remember_material_inputs(project)
    inputs = bridge.material_inputs(project)
    stale = bridge.stale_materials(project)
    accepted_count = 0
    for shot in project.shots:
        for k in stale.get(shot.id, ()):
            if kind in ("all", k) and _managed_file(getattr(shot, k), "projects"):
                bridge.material_entry(shot, k)["studio_accepted_hash"] = bridge.input_fingerprint(shot, k, inputs)
                accepted_count += 1
    if accepted_count:
        project.touch()
        store.save(project)
    return {"project": _project_payload(project), "accepted_count": accepted_count}


@app.post("/api/projects/{pid}/storyboard/confirm")
def api_confirm_storyboard(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    if not project.shots:
        raise HTTPException(status_code=400, detail="当前没有可确认的分镜")
    project.storyboard_text_hash = digest(project.working_text)
    project.touch()
    store.save(project)
    return {"project": _project_payload(project)}


# ─────────────────────────────────────────────────────────────────────────────
# Cover Extract & Generate
# ─────────────────────────────────────────────────────────────────────────────


@app.post("/api/projects/{pid}/cover/extract")
@app.post("/api/projects/{pid}/cover/suggest", name="api_project_cover_suggest")
@queue_dispatch.operation("cover_extract", "layout_style main_title style_key subtitle visual_only")
async def api_cover_extract(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    catalog = _cover_style_catalog()
    choice = _cover_style_selection(project, payload, catalog=catalog)
    style = _selected_cover_style(choice["style_key"], catalog)
    main_title = str(payload.get("main_title") or "").strip()
    existing_subtitle = str(payload.get("subtitle") or "").strip()
    visual_only = bool(payload.get("visual_only")) or bool(existing_subtitle)

    async def work(token, update):
        proj = store.load(pid)
        full_copy = (proj.working_text or proj.original_text or "").strip()
        if not full_copy:
            raise ValueError("当前项目没有文案内容，请先填写或识别文案")
        cfg = _recreation_stage_profile(proj, "recreation_review", _get_project_llm_profile(proj))
        fixed_title = main_title or proj.cover_title or proj.title
        if style.key == "monochrome_gold":
            visual_style = "黑白高反差纪实摄影"
        elif style.inherit_project_style:
            proj_style = project_style(proj, prompts, store)
            visual_style = f"{proj_style.get('name', '默认')}（{proj_style.get('positivePrompt', '')[:120]}）"
        else:
            visual_style = f"{style.name}（{style.description[:140]}）"
        scene_rule = (
            "画面描述用80～140字说明主体、场景、动作表情、道具、构图与光影，贴合正文和画风；"
            "严禁出现任何具体人名/化名、精确年龄数字、具体省市/单位地名或书名（如禁止写“大勇”“陆玉珍”“57岁”“黑龙江农场”），"
            "必须全部转化为生图模型可直接绘制的视觉特征（如“五十多岁、头发微霜、身穿深色旧棉袄的母亲”“皮肤黝黑、穿旧工装的中年男子”“北方老式农家土墙木桌屋内”）；"
            "画面描述里不写标题、播放按钮、博主名或水印。\n"
        )
        if visual_only:
            subtitle_hint = f"\n已有副标题（保持原样，不需重提）：{existing_subtitle}" if existing_subtitle else ""
            sys_prompt = (
                "你是短视频封面策划师。请根据用户提供的完整视频文案，仅提炼封面画面内容描述。\n"
                f"已有主标题（保持原样，仅供参考）：{fixed_title}{subtitle_hint}\n"
                f"封面画风：{visual_style}\n"
                f"参考排版风格：{style.name}（{style.description}）\n"
                f"{scene_rule}"
                '只返回 JSON 对象 {"scene":"画面内容"}。'
            )
            update("正在根据全文文案提取封面画面内容…", stage=0, percent=30, phase="cover_extract")
        else:
            sys_prompt = (
                "你是短视频封面策划师。请根据用户提供的完整视频文案写一句副标题，并提炼封面画面内容。\n"
                f"已有主标题（保持原样，仅供参考）：{fixed_title}\n"
                f"封面画风：{visual_style}\n"
                f"参考排版风格：{style.name}（{style.description}）\n"
                f"副标题用10～18字补充主标题，依据原文。{scene_rule}"
                '只返回 JSON 对象 {"subtitle":"副标题","scene":"画面内容"}。'
            )
            update("正在根据全文文案提取封面方案…", stage=0, percent=30, phase="cover_extract")
        api = API(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
        raw = await _limited("text", api.llm, sys_prompt, full_copy, proj.id + "/cover_prompt")
        text = str(raw or "").strip()
        try:
            parsed = json.loads(text[text.index("{"):text.rindex("}") + 1])
            scene = parsed.get("scene")
            if not isinstance(scene, str) or not scene.strip():
                raise ValueError()
            if visual_only:
                subtitle = existing_subtitle
            else:
                subtitle = parsed.get("subtitle")
                if not isinstance(subtitle, str) or not subtitle.strip():
                    raise ValueError()
        except (ValueError, AttributeError) as exc:
            raise ValueError(
                "AI 返回的画面内容不完整，请重新提取" if visual_only else "AI 返回的副标题或画面内容不完整，请重新提取"
            ) from exc
        existing_draft = store.setting(f"studio_cover_draft:{proj.id}", {})
        next_draft = dict(existing_draft) if isinstance(existing_draft, dict) else {}
        if not str(next_draft.get("visual_prompt") or "").strip():
            next_draft["visual_prompt"] = scene.strip()
            store.set_setting(f"studio_cover_draft:{proj.id}", next_draft)
        update("已提取封面画面内容" if visual_only else "已提取副标题和画面内容", stage=1, percent=100)
        return {
            "subtitle": subtitle.strip(),
            "scene": scene.strip(),
            "visual_prompt": scene.strip(),
            **({"visual_only": True} if visual_only else {}),
        }

    rec = tasks.submit("cover_extract", work, project_id=pid, lane="cover-extract",
                       initial_message="正在提取封面画面内容…" if visual_only else "正在提取副标题和画面内容…")
    return _task_submission(rec)


COVER_NEGATIVE_PROMPT = (
    "play button, video play icon, triangle play symbol, watermark, blogger handle, "
    "username, UI overlay, blurry text, garbled Chinese characters"
)


def _cover_recipe(proj, style, scene, title, subtitle, tag="", *, layouts=None, typeset=False, no_text=False, override=""):
    base_prompt = override or _build_cover_prompt(
        proj, scene, style, title, subtitle, tag, layouts=layouts, typeset=typeset, no_text=no_text,
    )
    if override and no_text:
        base_prompt += "\n" + COVER_NO_TEXT
    elif override and typeset:
        base_prompt += "\n生成完全无文字的底图，在标题位置留白。禁止可见文字、数字和印章。"
    elif override and style.typography:
        base_prompt += f"\n让「{style.name}」的画面、留白与标题融为一体，文字采用：{style.typography}。"
    prefix = str(project_style(proj, prompts, store).get("prefix") or "").strip() if style.inherit_project_style else ""
    prompt = base_prompt
    if prefix:
        reference = f"视觉质感参考：{prefix}"
        prompt = f"{reference}\n{base_prompt}" if no_text else f"{base_prompt}\n{reference}"
    prompt = cover_request_prompt(prompt)
    exclusions = [part.strip() for part in re.split(r"[，,、；;\n]", COVER_NEGATIVE_PROMPT + "，" + style.negative_prompt)]
    return base_prompt, prompt, "，".join(dict.fromkeys(part for part in exclusions if part))


def _cover_series_root(project):
    root = project
    visited = {project.id}
    while root.parent_project_id and root.parent_project_id not in visited:
        try:
            root = store.load(root.parent_project_id)
        except ValueError:
            break
        visited.add(root.id)
    return root


def _cover_style_selection(project, payload=None, *, root=None, catalog=None):
    payload = payload or {}
    root = root or _cover_series_root(project)
    inherited = root.id != project.id
    draft = store.setting("studio_cover_draft:" + root.id, {}) or {}
    state = _cover_state(root)
    active = (_find_cover(state["history"], state["active"]) or {}).get("config", {})
    catalog = catalog or _cover_style_catalog()
    policies = catalog["cover_style_pools"]
    all_styles = catalog["cover_styles"]
    visual_ids = {style["key"] for style in all_styles}
    visible_ids = {style["key"] for style in all_styles if not style.get("hidden")}
    pool_visual_ids = visible_ids or visual_ids
    title_ids = [style["key"] for style in catalog["cover_title_styles"]]

    def pool(kind, known):
        by_category = policies.get("tracks", {}).get(root.category, {})
        for choices in (by_category.get(kind, []), policies.get("default", {}).get(kind, [])):
            valid = [key for key in choices if key in known]
            if valid:
                return valid
        return []

    own_draft = (store.setting("studio_cover_draft:" + project.id, {}) or {}) if inherited else {}
    configs = [payload, own_draft, draft, active]
    visual = next((
        signed["key"] for config in configs for value in [config.get("style_key") or config.get("layout_style")]
        for signed in all_styles if value in (signed["key"], signed["name"])
    ), "")
    title_configs = [draft, active] if inherited else [payload, draft, active]
    title = next((config["title_style_key"] for config in title_configs if config.get("title_style_key") in title_ids), "")
    return {
        "style_key": visual or choose_cover_preset(pool("visual", pool_visual_ids), root.id, "visual", catalog["default_cover_style"]),
        "title_style_key": title or choose_cover_preset(pool("title", title_ids), root.id, "title", next(iter(title_ids), "")),
        "inherited": inherited,
        "series_name": root.title if inherited else "",
    }


@app.get("/api/projects/{pid}/cover/styles")
def api_project_cover_styles(pid: str):
    return _cover_style_selection(_load_project_or_404(pid))


_COVER_BACKGROUND_LOCK = threading.Lock()


def _cover_background_record(background_id):
    if not isinstance(background_id, str) or not re.fullmatch(r"[a-f0-9]{64}", background_id):
        return None
    path = store.root / "uploads" / "cover-backgrounds" / background_id / "background.png"
    path = _managed_file(str(path), "uploads")
    if not path:
        return None
    try:
        record = json.loads(path.with_name("metadata.json").read_text(encoding="utf-8"))
        return (path, record) if isinstance(record, dict) else None
    except (ValueError, OSError):
        return None


def _cover_background_path(background_id):
    entry = _cover_background_record(background_id)
    return entry[0] if entry and not entry[1].get("removed") else None


def _cover_background_payload(path, metadata):
    return {**metadata, "id": path.parent.name, "url": _media_url_for(path)}


@app.get("/api/cover-backgrounds")
def api_cover_backgrounds():
    library = store.root / "uploads" / "cover-backgrounds"
    items = []
    for entry in library.glob("*/metadata.json"):
        asset = _cover_background_record(entry.parent.name)
        if asset and not asset[1].get("removed"):
            items.append(_cover_background_payload(*asset))
    return {"backgrounds": sorted(items, key=lambda item: item.get("created", ""), reverse=True)}


@app.post("/api/cover-backgrounds")
async def api_add_cover_background(file: UploadFile = File(...)):
    from PIL import Image, ImageOps

    limit = 16 * 1024 * 1024
    content = await file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(status_code=413, detail="底图不能超过 16 MB")
    identifier = digest(content)
    directory = store.root / "uploads" / "cover-backgrounds" / identifier
    output = directory / "background.png"
    metadata = directory / "metadata.json"

    def persist():
        if asset := _cover_background_record(identifier):
            record = asset[1]
            if record.pop("removed", None):
                atomic_json(metadata, record)
            return record
        with Image.open(io.BytesIO(content)) as source:
            if (
                source.format not in {"JPEG", "PNG", "WEBP"}
                or getattr(source, "is_animated", False)
                or source.width * source.height > 24_000_000
            ):
                raise ValueError("请选择 2400 万像素以内的静态 JPG、PNG 或 WebP")
            image = ImageOps.exif_transpose(source).convert("RGB")
        directory.mkdir(parents=True, exist_ok=True)
        pending = directory / f"{uid()}.part"
        image.save(pending, format="PNG")
        pending.replace(output)
        name = re.split(r"[/\\]", file.filename or "底图")[-1][:120]
        record = {"name": name, "width": image.width, "height": image.height, "created": now()}
        atomic_json(metadata, record)
        return record

    try:
        def persist_locked():
            with _COVER_BACKGROUND_LOCK:
                return persist()

        info = await asyncio.to_thread(persist_locked)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(status_code=400, detail="底图无法读取。请选择 2400 万像素以内的静态 JPG、PNG 或 WebP") from exc
    return {"background": _cover_background_payload(output, info)}


@app.put("/api/cover-backgrounds/{background_id}")
def api_rename_cover_background(background_id: str, payload: dict[str, Any] = Body(...)):
    name = payload.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120 or any(ord(char) < 32 for char in name):
        raise HTTPException(status_code=400, detail="请输入 1–120 字的底图名称")
    with _COVER_BACKGROUND_LOCK:
        asset = _cover_background_record(background_id)
        if not asset or asset[1].get("removed"):
            raise HTTPException(status_code=404, detail="底图已移出图库")
        path, record = asset
        record["name"] = name.strip()
        atomic_json(path.with_name("metadata.json"), record)
        return {"background": _cover_background_payload(path, record)}


@app.delete("/api/cover-backgrounds/{background_id}")
def api_remove_cover_background(background_id: str):
    with _COVER_BACKGROUND_LOCK:
        asset = _cover_background_record(background_id)
        if not asset or asset[1].get("removed"):
            raise HTTPException(status_code=404, detail="底图已移出图库")
        path, record = asset
        record["removed"] = now()
        atomic_json(path.with_name("metadata.json"), record)
    return {"ok": True}


def _cover_generation_options(proj, payload):
    prompt_text = str(payload.get("prompt") or "").strip()
    root = _cover_series_root(proj)
    catalog = _cover_style_catalog()
    choice = _cover_style_selection(proj, payload, root=root, catalog=catalog)
    style = _selected_cover_style(choice["style_key"], catalog)
    style_key = style.key
    main_title = str(payload.get("main_title") or payload.get("cover_title") or payload.get("title") or "").strip()
    subtitle = str(payload.get("subtitle") or "").strip()
    episode_tag = str(payload.get("episode_tag") or payload.get("tag") or "").strip()
    visual_prompt = str(payload.get("visual_prompt") or payload.get("scene") or "").strip()
    ratio = "9:16"
    resolution = str(payload.get("resolution") or "2K").strip()

    layouts = {field: _cover_text_layout(payload, field) for field in COVER_LAYOUT_FIELDS}
    main_title = main_title or proj.cover_title or proj.title or "精彩好书推荐"
    mode = payload.get("text_mode") or "ai"
    if mode not in {"ai", "typeset", "fixed", "none"}:
        raise ValueError("封面成图方式无效")
    no_text = mode == "none"
    title_lines = [] if no_text else cover_text_lines(main_title, style, layouts["title_layout"])
    subtitle_lines = [] if no_text else cover_text_lines(subtitle, style, layouts["subtitle_layout"], subtitle=True)
    typeset = mode in {"typeset", "fixed"}
    background_id = payload.get("background_id") if mode == "fixed" else ""
    if background_id and not _cover_background_path(background_id):
        raise ValueError("所选底图不可用，请重新选择")
    fixed = (background_id or COVER_FIXED_BACKGROUNDS.get(style.key)) if mode == "fixed" else None
    if mode == "fixed" and not fixed:
        raise ValueError("当前画风没有固定底图，请选择带底图的画风")
    scene_desc = visual_prompt
    if not prompt_text and not scene_desc:
        snippet = (proj.working_text or proj.original_text or proj.title or "")[:160].replace("\n", " ")
        mood = "黑白纪实场景" if style_key == "monochrome_gold" else "具有视觉冲击力的电影场景"
        topic = f"围绕主题「{' '.join(title_lines)}」" if title_lines else ""
        scene_desc = f"{topic}设计{mood}，画面内容取材自：{snippet}"
    base_prompt, prompt, negative = _cover_recipe(
        root, style, scene_desc, main_title, subtitle, episode_tag, layouts=layouts, typeset=typeset,
        override=prompt_text, no_text=no_text,
    )
    cfg = {"id": "fixed", "provider": "local", "model": ""} if fixed else get_image_profile(proj, require_text=mode == "ai")
    if fixed:
        source_name = "已上传的底图" if background_id else f"「{style.name}」的固定底图"
        base_prompt = prompt = f"使用{source_name}，按「{style.name}」的封面风格叠加标题。"
    preview = {"prompt": prompt, "negative_prompt": negative}
    provider = cfg["provider"]
    if provider in {"ark", "apimart", "neko", "openai"}:
        preview = {"prompt": f"{prompt}\n避免：{negative}", "negative_prompt": ""}
    elif provider == "stepfun" and float(cfg.get("cfg_scale", 1.0)) <= 1:
        preview["negative_prompt"] = ""
    preview.update(main_title_lines=title_lines, subtitle_lines=subtitle_lines)
    applied_tag = "" if no_text else episode_tag
    preview["signature"] = digest([preview, cfg["id"], cfg["model"], ratio, resolution, style, layouts, mode,
                                   title_lines, subtitle_lines, applied_tag, background_id])
    config = {"main_title": "\n".join(title_lines), "subtitle": "\n".join(subtitle_lines),
              "main_title_input": main_title, "subtitle_input": subtitle,
              "main_title_lines": title_lines, "subtitle_lines": subtitle_lines,
              "episode_tag": applied_tag, "episode_tag_input": episode_tag, "visual_prompt": visual_prompt,
              "ratio": ratio, "resolution": resolution, "layout_style": style.name,
              "style_key": style.key, "style_recipe": style._asdict(), "text_mode": mode, "fixed_background": fixed,
              "typeset_preset": style.typeset_preset if typeset else "",
              "background_id": background_id or "",
              "prompt": base_prompt, "negative_prompt": negative, "model": cfg["model"], **layouts}
    return config, cfg, prompt, preview


@app.put("/api/projects/{pid}/cover/draft")
def api_save_cover_draft(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _load_project_or_404(pid)
    draft = {key: str(payload.get(key) or "") for key in (
        "main_title", "subtitle", "episode_tag", "visual_prompt", "ratio", "resolution", "layout_style", "text_mode",
        "style_key", "title_style_key",
    )}
    for key in ("main_title", "subtitle", "episode_tag"):
        if f"{key}_input" in payload:
            draft[key] = str(payload[f"{key}_input"] or "")
    draft = {key: value for key, value in draft.items() if key not in {"style_key", "title_style_key"} or value}
    if background_id := payload.get("background_id"):
        if not _cover_background_path(background_id):
            raise HTTPException(status_code=400, detail="所选底图不可用，请重新选择")
        draft["background_id"] = background_id
    try:
        draft.update({field: _cover_text_layout(payload, field) for field in COVER_LAYOUT_FIELDS if field in payload})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.set_setting("studio_cover_draft:" + pid, draft)
    return {"draft": draft}


@app.post("/api/projects/{pid}/cover/prompt-preview")
def api_cover_prompt_preview(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    try:
        _, _, _, preview = _cover_generation_options(proj, payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return preview


@app.post("/api/projects/{pid}/cover/generate")
@queue_dispatch.operation("cover_generate", "background_id cover_title duplicate_policy episode_tag layout_style main_title preview_signature prompt ratio resolution scene style_key subtitle subtitle_layout tag text_mode title title_layout visual_prompt")
async def api_cover_generate(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    _load_project_or_404(pid)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        previous_cover = _cover_state(proj)
        text_fields = ("working_text", "original_text", "title", "book_name", "person_name", "cover_title")
        config, cfg, prompt, preview = _cover_generation_options(proj, payload)
        font_path = cover_typeset_font() if config["text_mode"] in {"typeset", "fixed"} else None
        if payload.get("preview_signature") and payload["preview_signature"] != preview["signature"]:
            raise ValueError("封面提示词已变化，请重新查看后再生成")
        cover_dir = store.project_dir(proj) / "cover"
        if config["fixed_background"]:
            update("正在合成固定底图和标题", stage=0, percent=30, phase="cover_render")
            cover_path = (_cover_background_path(config["background_id"]) if config["background_id"]
                          else Path(__file__).resolve().parent.parent / "frontend" / "public" / config["fixed_background"].lstrip("/"))
            if not cover_path or not cover_path.is_file():
                raise ValueError("固定底图文件不可用")
            cover_dir.mkdir(parents=True, exist_ok=True)
        else:
            update("已整理排版和提示词，等待模型生成封面", stage=0, percent=30, phase="cover_render")
            image_api = CoverImageAPI if config["text_mode"] == "ai" else API
            api = image_api(store, cfg, token, lambda msg: update(msg, stage=0, percent=60))
            info = await _limited("image", api.image, prompt, config["negative_prompt"], config["ratio"],
                                  config["resolution"], cover_dir, proj.id + "/cover", force=True)
            cover_path = Path(info["path"]).resolve()
            if not cover_path.is_file() or not cover_path.is_relative_to(cover_dir.resolve()):
                raise ValueError("生成结果未保存在项目封面目录")
        if font_path:
            final_path = cover_dir / f"{uid()}-typeset.png"
            await asyncio.to_thread(typeset_cover, cover_path, final_path, config, font_path)
            cover_path = final_path
        cover_3x4_path = cover_dir / f"{cover_path.stem}-3x4.png"
        await asyncio.to_thread(crop_cover_to_3x4, cover_path, cover_3x4_path)
        update("封面已生成，正在写入项目", phase="cover_write")
        revision = uid()
        candidate = {"id": revision, "path": str(cover_path), "path_3x4": str(cover_3x4_path), "created": now(), "config": config}

        def add_cover(target, state):
            first_frame = state.get("first_frame") if state["history"] else True
            target._pending_studio_settings = {"studio_cover": {
                **state, "history": [*state["history"], candidate], "active": revision, "first_frame": bool(first_frame),
            }}
            target.touch()

        def apply(latest):
            state = _cover_state(latest)
            if any(getattr(latest, field) != getattr(proj, field) for field in text_fields) or any(
                state[field] != previous_cover[field] for field in ("active", "history")
            ):
                raise bridge.ProjectConflict()
            try:
                latest_preview = _cover_generation_options(latest, payload)[3]
            except ValueError as exc:
                raise bridge.ProjectConflict() from exc
            if latest_preview["signature"] != preview["signature"]:
                raise bridge.ProjectConflict()
            add_cover(latest, state)

        add_cover(proj, previous_cover)
        if token.event.is_set():
            bridge.preserve_task_candidate(proj)
            token.check()
        try:
            saved = _save_scoped_result(pid, apply)
        except bridge.ProjectConflict:
            bridge.preserve_task_candidate(proj)
            raise
        update("封面图生成完成", stage=1, percent=100)
        return {
            "path": str(cover_path),
            "cover_image": str(cover_path),
            "cover_image_3x4": str(cover_3x4_path),
            "image_url": str(cover_path),
            "prompt": preview["prompt"],
            "project": _project_payload(saved),
        }

    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("cover_generate", work, project_id=pid, lane="cover", operation="cover",
                       initial_message="正在生成封面图…", duplicate_policy=dup_policy)
    return _task_submission(rec)


@app.put("/api/projects/{pid}/cover/selection")
def api_choose_cover(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    state = _cover_state(project)
    if "cover_id" in payload:
        candidate = _find_cover(state["history"], payload["cover_id"])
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


def _split_timed_cues(text: str, start_us: int, end_us: int, limit: int, provenance: str) -> list[dict[str, Any]]:
    parts = split_caption_text(text, limit) or [text]
    duration = end_us - start_us
    if duration < len(parts) * 1000:
        parts = [text]
    total_chars = sum(map(len, parts))
    consumed_chars = 0
    offset = start_us
    cues = []
    for index, part in enumerate(parts):
        consumed_chars += len(part)
        end = end_us if index == len(parts) - 1 else start_us + round(duration * consumed_chars / total_chars)
        cues.append({"id": uid(), "start_us": offset, "end_us": end, "text": part, "provenance": provenance})
        offset = end
    return cues


def _project_protected_terms(proj: Project | None) -> tuple[str, ...]:
    if proj is None:
        return ()
    terms: list[str] = []
    for field in ("person_name", "book_name"):
        raw_val = str(getattr(proj, field, "") or "")
        terms.extend(part for part in re.split(r"[、，,和与及《》\s]+", raw_val) if len(part) > 1)
    pmap = getattr(proj, "pronunciation_map", None) or {}
    if isinstance(pmap, dict):
        terms.extend(k for k in pmap if isinstance(k, str) and len(k) > 1)
    return tuple(dict.fromkeys(terms))


def _resegment_shot_subtitles(
    shot: Shot,
    limit: int,
    protected_terms: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Merge existing shot cues, re-split with word/short-clause rules, and preserve timing."""
    raw_cues = sorted(
        (c for c in (shot.subtitles or []) if isinstance(c, dict)),
        key=lambda c: (int(c.get("start_us", 0)), int(c.get("end_us", 0))),
    )
    if not raw_cues:
        spoken = str(shot.text or "").strip()
        if spoken and int(getattr(shot, "duration_us", 0) or 0) > 0:
            return _split_timed_cues(spoken, 0, int(shot.duration_us), limit, "resegmented")
        return []

    char_timeline: list[tuple[int, int]] = []
    merged_chunks: list[str] = []
    prev_ed: int | None = None
    prev_len = 0
    for cue in raw_cues:
        txt = re.sub(r"\s+", " ", str(cue.get("text") or "")).strip()
        if not txt:
            continue
        chars = [ch for ch in txt if not ch.isspace()]
        if not chars:
            continue
        st = max(0, int(cue.get("start_us", 0)))
        ed = max(st + 34_000, int(cue.get("end_us", st + 34_000)))
        span = ed - st
        n = len(chars)
        for idx, _ch in enumerate(chars):
            c_st = st + round(span * idx / n)
            c_ed = ed if idx == n - 1 else st + round(span * (idx + 1) / n)
            char_timeline.append((c_st, max(c_st + 1_000, c_ed)))
        if merged_chunks:
            has_pause = prev_ed is not None and (st - prev_ed >= 250_000)
            if has_pause and prev_len > 3 and n > 3:
                merged_chunks.append("\n" + txt)
            elif (
                merged_chunks[-1][-1].isascii()
                and merged_chunks[-1][-1].isalnum()
                and txt[0].isascii()
                and txt[0].isalnum()
            ):
                merged_chunks.append(" " + txt)
            else:
                merged_chunks.append(txt)
        else:
            merged_chunks.append(txt)
        prev_ed = ed
        prev_len = n

    if not merged_chunks or not char_timeline:
        return []

    merged_text = "".join(merged_chunks).strip()
    parts = split_caption_text(merged_text, limit, protected_terms=protected_terms) or [merged_text]
    part_char_counts = [len(re.sub(r"\s+", "", p)) for p in parts]
    max_dur = int(getattr(shot, "duration_us", 0) or 0)

    if sum(part_char_counts) != len(char_timeline) or any(n <= 0 for n in part_char_counts):
        first_st = char_timeline[0][0]
        last_ed = max(first_st + len(parts) * 34_000, char_timeline[-1][1])
        if max_dur > 0:
            last_ed = min(max_dur, last_ed)
        return _split_timed_cues(merged_text, first_st, last_ed, limit, "resegmented")

    out: list[dict[str, Any]] = []
    cursor = 0
    for part, count in zip(parts, part_char_counts):
        seg_slice = char_timeline[cursor : cursor + count]
        cursor += count
        st = seg_slice[0][0]
        ed = max(st + 34_000, seg_slice[-1][1])
        if out and st < out[-1]["end_us"]:
            st = out[-1]["end_us"]
            ed = max(st + 34_000, ed)
        if max_dur > 0 and ed > max_dur:
            ed = max_dur
            if ed <= st:
                return _split_timed_cues(merged_text, char_timeline[0][0], max_dur, limit, "resegmented")
        out.append({"id": uid(), "start_us": st, "end_us": ed, "text": part, "provenance": "resegmented"})
    return out


def _resolve_shot_spoken_text(proj: Project, shot: Shot, shot_index: int) -> str:
    """Resolve spoken narration for TTS: prefer synced voice_script aligned by paragraph/shot."""
    voice_script = str(getattr(proj, "voice_script", "") or "").strip()
    base_text = ""
    if voice_script:
        paras = [p.strip() for p in re.split(r"\r?\n\s*\r?\n", voice_script) if p.strip()]
        if len(paras) == 1 and "\n" in voice_script:
            lines = [ln.strip() for ln in voice_script.splitlines() if ln.strip()]
            if len(lines) == len(proj.shots):
                paras = lines
        if len(paras) == len(proj.shots) and 0 <= shot_index < len(paras):
            base_text = clean_storyboard_narration(paras[shot_index])
        elif len(proj.shots) == 1:
            base_text = clean_storyboard_narration(voice_script)
    if not base_text:
        base_text = clean_storyboard_narration(shot.text)
    return apply_pronunciation_map(base_text, getattr(proj, "pronunciation_map", None))


@app.post("/api/projects/{pid}/audio/tts")
@app.post("/api/projects/{pid}/audio/batch", name="api_project_audio_batch")
@queue_dispatch.operation("tts", "concurrency duplicate_policy only_missing shot_index shot_ref")
async def api_project_tts(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    initial = _load_project_or_404(pid)
    shot_ref = payload.get("shot_ref", payload.get("shot_index"))
    if shot_ref is not None:
        shot_ref = initial.shots[_resolve_shot_index(initial, str(shot_ref))].id

    limit = _requested_concurrency(payload)

    async def work(token, update):
        proj = _load_project_or_404(pid)
        if not proj.shots:
            raise ValueError("请先分镜")
        _require_storyboard(proj)
        single = shot_ref is not None
        if single:
            idx = _resolve_shot_index(proj, str(shot_ref))
            if (payload.get("only_missing") and idx not in material_plan(proj)["audio"]
                    and "audio" not in bridge.stale_materials(proj).get(shot_ref, ())):
                return {"generated": 0}
            indices = [idx]
        else:
            indices = material_plan(proj)["audio"]
            if not indices:
                return {"project": _project_payload(proj), "errors": [], "generated": 0}

        baselines = {proj.shots[i].id: copy.deepcopy(proj.shots[i]) for i in indices}
        inputs = bridge.material_inputs(proj)
        storyboard_input = (proj.working_text, proj.storyboard_text_hash, proj.subtitle_max_chars)
        project_name = (proj.title, proj.book_name)
        cfg = get_tts_profile(proj)
        def progress(message):
            if message.startswith("复用已经完成的第 "):
                bridge.record_cache_hit("tts", cfg)
            update(message, stage=0)

        errors: list[str] = []
        total = len(indices)
        completed = 0
        retained = []
        request_slots = asyncio.Semaphore(limit)

        async def synthesize_one(i):
            nonlocal completed
            async with request_slots:
                token.check()
                s = proj.shots[i]
                baseline = baselines[s.id]
                api = API(store, cfg, token, progress)

                def apply(latest):
                    target = next((shot for shot in latest.shots if shot.id == s.id), None)
                    if (target is None
                            or (single and not payload.get("only_missing") and (latest.title, latest.book_name) != project_name)
                            or (latest.working_text, latest.storyboard_text_hash, latest.subtitle_max_chars) != storyboard_input
                            or bridge.input_fingerprint(target, "audio", bridge.material_inputs(latest))
                            != bridge.input_fingerprint(baseline, "audio", inputs)
                            or any(getattr(target, field) != getattr(baseline, field) for field in AUDIO_RESULT_FIELDS)):
                        raise bridge.ProjectConflict()
                    _copy_shot_result(target, s, baseline, AUDIO_RESULT_FIELDS)
                update(
                    f"正在生成第 {i + 1} 镜配音",
                    stage=0, phase="tts_render", work=(completed, total, "镜"),
                    percent=round(95 * (completed + len(errors) + len(retained)) / max(1, total)),
                )
                try:
                    spoken_text = _resolve_shot_spoken_text(proj, s, i)
                    if not spoken_text.strip():
                        raise ValueError("该镜旁白为空，请先填写文案")
                    try:
                        info = await _limited(
                            "tts", api.synthesize,
                            spoken_text,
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
                            safe_text = await _limited("text", llm_tts_safety_rewrite, llm_api, s.text, f"{proj.id}/{s.id}/tts-safety")
                        except Exception:
                            safe_text = ""
                        if not safe_text or safe_text.strip() == s.text.strip():
                            safe_text = neutralize_for_tts_review(s.text)
                        try:
                            info = await _limited(
                                "tts", api.synthesize,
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
                            info = await _limited(
                                "tts", api.synthesize,
                                strict_text,
                                proj.voice_id,
                                proj.speed,
                                store.project_dir(proj) / "audio",
                                proj.id + "/" + s.id,
                                force=True,
                            )
                        info["tts_safety_rewritten"] = True
                    update(f"正在整理第 {i + 1} 镜的音频和字幕", phase="audio_process", work=(completed, total, "镜"))
                    audio_path, duration_us, audio_hash = info["path"], info["duration_us"], info["input_hash"]
                    subs = info.get("subtitles") or []
                    if not subs and s.text.strip():
                        if duration_us <= 0:
                            raise ValueError("配音时长无效")
                        chars = max(6, int(proj.subtitle_max_chars or 9))
                        subs = _split_timed_cues(s.text.strip(), 0, duration_us, chars, "tts_auto")
                    s = replace(s, audio=audio_path, duration_us=duration_us, subtitles=subs, audio_hash=audio_hash,
                                audio_history=[*s.audio_history, {**info, "source": "tts",
                                               "studio_input_hash": bridge.input_fingerprint(s, "audio", inputs)}],
                                status="配音已完成")
                    proj.shots[i] = s
                    if token.event.is_set():
                        if not project_issues(proj):
                            bridge.preserve_task_candidate(proj, s.id)
                        token.check()
                    update(f"正在写入第 {i + 1} 镜配音和字幕", phase="write", work=(completed, total, "镜"))
                    try:
                        _save_scoped_result(pid, apply)
                    except bridge.ProjectConflict:
                        if bridge.preserve_task_candidate(proj, s.id):
                            retained.append(i + 1)
                        else:
                            errors.append(f"第 {i + 1} 镜配音未能保留")
                        if single:
                            raise
                        return
                    completed += 1
                    update(f"第 {i + 1} 镜已写入", work=(completed, total, "镜"))
                except (bridge.Cancelled, bridge.ProjectConflict):
                    raise
                except Exception as exc:
                    token.check()
                    s = replace(baseline, status="配音失败")
                    message = f"第 {i + 1} 镜：{exc}"
                    try:
                        _save_scoped_result(pid, apply)
                    except bridge.ProjectConflict:
                        pass
                    except (OSError, sqlite3.Error) as status_error:
                        message += f"（未能保存失败状态：{status_error}）"
                    errors.append(message)

        outcomes = await asyncio.gather(*(synthesize_one(i) for i in indices), return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, BaseException):
                raise outcome

        if len(errors) == total:
            raise ValueError("；".join(errors))
        update(f"已写入 {completed}/{total} 镜"
               + (f"，{len(errors)} 镜失败" if errors else "")
               + (f"，{len(retained)} 镜已保留，请查看待采纳素材" if retained else ""),
               stage=1, percent=100, work=(completed, total, "镜"))
        return {"project": _project_payload(_load_project_or_404(pid)), "errors": errors,
                "generated": completed, "retained": retained}

    dup_policy = str(payload.get("duplicate_policy") or "dedup").strip().lower()
    rec = tasks.submit("tts", work, project_id=pid, lane="audio", phase="prepare", operation=shot_ref or "batch",
                       initial_message="正在读取旁白和配音设置…", duplicate_policy=dup_policy)
    return _task_submission(rec)


_PREVIEW_BACKGROUNDS = OrderedDict()
_PREVIEW_BACKGROUNDS_LOCK = threading.Lock()


def _preview_background(project, shot_index, canvas):
    from PIL import Image

    shot = project.shots[shot_index]
    path = Path(shot.image)
    info = path.stat()
    key = (
        path, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, canvas, shot_index, len(project.shots),
        digest([shot.crop, shot.fit, shot.scale, shot.x, shot.y, shot.motion, shot.duration_us,
                shot.dynamics_override, project.dynamics_template]),
    )
    with _PREVIEW_BACKGROUNDS_LOCK:
        pixels = _PREVIEW_BACKGROUNDS.get(key)
        if pixels is not None:
            _PREVIEW_BACKGROUNDS.move_to_end(key)
    if pixels is not None:
        return Image.frombytes("RGB", canvas, pixels)
    frame = compose_frame(shot, canvas, 0.0, project, shot_index)
    with _PREVIEW_BACKGROUNDS_LOCK:
        _PREVIEW_BACKGROUNDS[key] = frame.tobytes()
        if len(_PREVIEW_BACKGROUNDS) > 16:
            _PREVIEW_BACKGROUNDS.popitem(last=False)
    return frame


@app.post("/api/projects/{pid}/preview-frame")
def api_preview_frame(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> Response:
    p = _load_project_or_404(pid, track_changes=False)
    indices = []
    for field in ("shot_index", "cue_index"):
        raw_index = payload.get(field)
        if raw_index is None or raw_index == "":
            raw_index = 0
        if not re.fullmatch(r"[0-9]{1,10}", str(raw_index)):
            raise HTTPException(status_code=400, detail=f"{field} 必须是非负整数")
        indices.append(int(raw_index))
    shot_idx, cue_idx = indices
    if shot_idx >= max(1, len(p.shots)):
        raise HTTPException(status_code=400, detail="预览镜头超出范围")
    # Apply temporary preview overrides if passed from frontend so live preview reacts immediately
    for fld in (
        "subtitle_preset",
        "subtitle_font",
        "subtitle_intro",
        "subtitle_outro",
        "subtitle_loop",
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
    try:
        validate_subtitle_style(p)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if type(p.title_template_version) is not int or p.title_template_version not in (0, 1):
        raise HTTPException(status_code=400, detail="标题样式版本无效")
    w, h, invalid_canvas = _canvas_dimensions({"width": p.width, "height": p.height})
    if invalid_canvas or any(type(shot.duration_us) is not int or shot.duration_us <= 0 for shot in p.shots):
        raise HTTPException(status_code=400, detail="画布尺寸或镜头时长无效")
    opacity = _validated_disclaimer_opacity(
        payload["disclaimer_opacity"] if "disclaimer_opacity" in payload else _disclaimer_opacity(p)
    )
    factor = 640 / max(w, h)
    canvas = (max(1, round(w * factor)), max(1, round(h * factor)))

    from PIL import Image

    frame_us = 0
    if p.shots and 0 <= shot_idx < len(p.shots):
        frame_us = sum(shot.duration_us for shot in p.shots[:shot_idx])
        shot = p.shots[shot_idx]
        laid_out = layout_subtitles(p, shot.subtitles) if shot.subtitles else []
        if cue_idx >= max(1, len(laid_out)):
            raise HTTPException(status_code=400, detail="预览字幕超出范围")
        if laid_out:
            caption = laid_out[cue_idx]["text"]
            frame_us += laid_out[cue_idx]["start_us"]
        else:
            caption = (shot.text or "").strip()[: max(4, p.subtitle_max_chars)]
        try:
            frame = (_preview_background(p, shot_idx, canvas) if shot.image and Path(shot.image).is_file()
                     else Image.new("RGB", canvas, "#141821"))
        except (OSError, TypeError, ValueError, Image.DecompressionBombError) as exc:
            raise HTTPException(status_code=400, detail="无法读取镜头图片或构图参数无效") from exc
    else:
        if cue_idx:
            raise HTTPException(status_code=400, detail="预览字幕超出范围")
        frame = Image.new("RGB", canvas, "#141821")
        caption = "字幕效果预览示例"

    total_us = sum(shot.duration_us for shot in p.shots) or 2_000_000
    rendered = overlay_project_titles(overlay_subtitle(frame, p, caption), p, frame_us, total_us, opacity)
    buf = io.BytesIO()
    rendered.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


def _configured_draft_root(saved: Any) -> str:
    return str(saved or "").strip() or str(store.root / "drafts")


def _default_archive_root():
    return store.root.parent / "archives"


def _archive_latest_materials(pid, token, update):
    project = store.load(pid)
    try:
        _require_storyboard(project)
    except ValueError:
        return {}
    if (not project.shots or not all(_file_exists(shot.image) and _file_exists(shot.audio) for shot in project.shots)
            or bridge.stale_materials(project)):
        return {}
    custom_root = store.setting("studio_archive_root:" + pid, "")
    dest = Path(custom_root) if custom_root else project_archive_directory(
        Path(store.setting("archive_root", "") or _default_archive_root()), project.title, pid
    )
    update("正在归档当前分镜图片和配音…")
    package = archive_shots(dest, project, token.check)
    cover, current_draft = _studio_draft_inputs(project, _cover_state(project))
    latest = next((item for item in reversed(project.exports)
                   if item.get("content_hash") == current_draft and Path(item.get("path") or "").is_absolute()), None)
    if (latest and (Path(latest["path"]) / "hu-buddy-manifest.json").is_file()
            and _draft_media_matches(project, cover, latest)):
        update("正在备份剪映草稿使用的音频…")
        archive_draft_audio(package, latest["path"], token.check)
    token.check()
    if store.setting("studio_archive_root:" + pid, "") == custom_root:
        store.set_setting("studio_archive_path:" + pid, str(package))
    update("成品素材已归档", percent=100)
    return {"archive_path": str(package)}


def _relocate_draft_folder(src_dir: Path, target_dir: Path) -> None:
    """Safely replace target_dir with src_dir and rewrite internal draft paths to target_dir."""
    old_str, new_str = str(src_dir), str(target_dir)
    old_posix, new_posix = src_dir.as_posix(), target_dir.as_posix()

    def _walk(val: Any) -> Any:
        if isinstance(val, str):
            return val.replace(old_str, new_str).replace(old_posix, new_posix)
        if isinstance(val, list):
            return [_walk(v) for v in val]
        if isinstance(val, dict):
            return {k: _walk(v) for k, v in val.items()}
        return val

    for fname in ("draft_content.json", "draft_meta_info.json"):
        fpath = src_dir / fname
        if fpath.is_file():
            data = json.loads(fpath.read_text(encoding="utf-8"))
            data = _walk(data)
            if fname == "draft_meta_info.json" and isinstance(data, dict):
                data["draft_name"] = target_dir.name
                data["draft_fold_path"] = new_str
                data["draft_root_path"] = str(target_dir.parent)
            atomic_json(fpath, data)

    backup_dir = target_dir.parent / f".backup-{target_dir.name}-{uid()[:6]}"
    moved_old = False
    try:
        if target_dir.exists():
            shutil.move(str(target_dir), str(backup_dir))
            moved_old = True
        shutil.move(str(src_dir), str(target_dir))
        if moved_old and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
    except Exception:
        if moved_old and backup_dir.exists() and not target_dir.exists():
            shutil.move(str(backup_dir), str(target_dir))
        raise


@app.post("/api/projects/{pid}/archive-assets")
def api_archive_project_assets(pid: str) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    dest_dir = Path(_ensure_dated_project_dir(proj) or _default_archive_root())
    cover_state = _cover_state(proj)
    active_cover = _find_cover(cover_state["history"], cover_state["active"])
    cover_9x16 = Path(active_cover["path"]) if active_cover and _file_exists(active_cover.get("path")) else None
    cover_3x4 = Path(active_cover["path_3x4"]) if active_cover and _file_exists(active_cover.get("path_3x4")) else None
    if cover_9x16 is None:
        legacy_cover = store.root / "projects" / proj.id / "cover" / "cover.png"
        if legacy_cover.is_file():
            cover_9x16 = legacy_cover
    cover_draft = store.setting(f"studio_cover_draft:{pid}", {}) or {}
    saved_files = archive_project_assets(
        dest_dir,
        proj,
        store.project_dir(proj),
        cover_9x16=cover_9x16,
        cover_3x4=cover_3x4,
        cover_draft=cover_draft,
        concat_audio_fn=concat_audio,
    )
    store.set_setting(f"studio_archive_path:{pid}", str(dest_dir))
    return {"archive_dir": str(dest_dir), "files": saved_files, "project": _project_payload(proj)}


@app.post("/api/projects/{pid}/export")
@app.post("/api/projects/{pid}/export/jianying", name="api_project_export_jianying")
@queue_dispatch.operation("export", "draft_root only_missing overwrite_existing")
async def api_project_export(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    _load_project_or_404(pid)
    override = payload.get("draft_root")
    draft_root = str(override).strip() if override else _configured_draft_root(store.setting("draft_root", ""))
    overwrite_existing = payload.get("overwrite_existing") is not False

    async def work(token, update):
        proj = store.load(pid)
        if not draft_root:
            raise ValueError("请先在系统设置中配置剪映草稿根目录")
        require_valid_project(proj)
        if bridge.stale_materials(proj):
            raise ValueError("部分镜头素材对应的输入已变更，请先确认沿用或重新生成")
        disclaimer_opacity = _disclaimer_opacity(proj)
        cover, export_hash = _studio_draft_inputs(proj, _cover_state(proj), disclaimer_opacity=disclaimer_opacity)
        existing = _existing_queue_draft(proj, export_hash, draft_root) if payload.get("only_missing") else None
        if existing and await _limited("export", asyncio.to_thread, _draft_media_matches, proj, cover, existing):
            return {"export_path": existing["path"], "project": _project_payload(proj)}
        missing_bgm, zero_gain = _draft_bgm_issues(proj)
        if zero_gain:
            raise ValueError("配乐增益为 0，请调高增益或选择不加背景音乐")
        if missing_bgm:
            raise ValueError("自定义背景音乐不可用，请重新上传或切换配乐模式")
        update("正在校验素材并打包剪映草稿…", stage=0, percent=15)

        def report_export(message):
            token.check()
            update(str(message), stage=1, percent=60)

        playlist = _music_playlist(proj) if proj.bgm_mode == "custom" else []
        visual = store.setting("studio_visual_assets:" + pid, {})
        def _run_export():
            _validate_draft_supplements(proj, cover, playlist)
            export_project = _prepare_export_project(proj)
            source_media_hash = _draft_media_hash(export_project, cover, playlist)
            with tempfile.TemporaryDirectory(prefix="studio-bgm-") as temporary:
                if len(playlist) > 1:
                    compiled = Path(temporary) / "playlist.mp3"
                    concat_audio(playlist, compiled)
                    export_project.bgm = str(compiled)
                result = build_draft(export_project, draft_root, progress=report_export,
                                     disclaimer_opacity=disclaimer_opacity)
            if source_media_hash:
                result["source_media_hash"] = source_media_hash
            apply_visual_assets(result["path"], visual)
            if cover:
                result["cover_first_frame_us"] = prepend_cover_frame(result["path"], cover, export_project)
            if overwrite_existing:
                resolved_root = Path(draft_root).resolve()
                prev_target = None
                for item in reversed(proj.exports or []):
                    raw_prev = item.get("path") if isinstance(item, dict) else ""
                    if not raw_prev:
                        continue
                    cand = Path(str(raw_prev))
                    if cand.is_absolute() and cand.parent.resolve() == resolved_root and cand.exists():
                        prev_target = cand
                        break
                new_path = Path(result["path"])
                if prev_target is not None and prev_target.resolve() != new_path.resolve():
                    _relocate_draft_folder(new_path, prev_target)
                    from app.draft import validate_draft
                    validate_draft(prev_target, prev_target)
                    result["path"] = str(prev_target)
                    result["name"] = prev_target.name
                    result["overwritten"] = True
            record = bridge.active_task.get()
            if record and record.get("durable"):
                record["draft_receipt"] = {**result, "content_hash": export_hash, "created": now()}
                tasks.queue.save_task(record)
            return result

        out = await _limited("export", asyncio.to_thread, _run_export)
        export_path = out["path"]
        token.check()
        entry = {**out, "content_hash": export_hash, "created": now()}
        latest = _save_scoped_result(pid, lambda project: project.exports.append(entry))
        update("剪映草稿导出成功", stage=2, percent=100)
        return {"export_path": export_path, "project": _project_payload(latest)}

    rec = tasks.submit("export", work, project_id=pid, initial_message="正在导出剪映草稿…")
    return _task_submission(rec)


def _is_selectable_bgm(path: Path, folder: Path) -> bool:
    return (
        path.is_relative_to(folder)
        and not path.is_relative_to(folder / BGM_INCOMING_DIR)
        and path.suffix.lower() in BGM_EXTENSIONS
    )


def _validate_bgm_audio(path: Path) -> None:
    try:
        if audio_duration(str(path)) <= 0:
            raise ValueError("空音频")
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="背景音乐无法解码") from exc


def _select_bgm(project: Project, path: Path) -> dict[str, Any]:
    project.bgm = str(path)
    project.bgm_mode = "custom"
    store.save(project)
    return {"project": _project_payload(project)}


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
    received = folder / BGM_INCOMING_DIR
    received.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uid()}-{filename}"
    partial = received / target.name
    with partial.open("xb") as out:
        while chunk := await file.read(1024 * 1024):
            out.write(chunk)
    await asyncio.to_thread(_validate_bgm_audio, partial)
    partial.replace(target)
    project.bgm = str(target)
    project.bgm_mode = "custom"
    project._pending_studio_settings = {"studio_bgm_playlist": [str(target)]}
    store.save(project)
    return {"project": _project_payload(project)}


@app.put("/api/projects/{pid}/bgm")
def api_select_project_bgm(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    requested = payload.get("paths", [payload.get("path")])
    if not isinstance(requested, list) or not requested or len(requested) > 20:
        raise HTTPException(status_code=400, detail="请选择 1～20 首配乐")
    tracks = [_project_music_file(project, path) for path in requested]
    if any(path is None for path in tracks):
        raise HTTPException(status_code=400, detail="请选择本项目上传的配乐或素材库中的可用配乐")
    try:
        for path in tracks:
            if audio_duration(str(path)) <= 0:
                raise ValueError("空音频")
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail="背景音乐无法解码") from exc
    project.bgm = str(tracks[0])
    project.bgm_mode = "custom"
    project._pending_studio_settings = {"studio_bgm_playlist": [str(path) for path in tracks]}
    store.save(project)
    return {"project": _project_payload(project)}


# ─────────────────────────────────────────────────────────────────────────────
# Local GPU Whisper ASR & Subtitle Calibration / Alignment
# ─────────────────────────────────────────────────────────────────────────────


_WHISPER_SETTING_KEYS = ("whisper_url", "whisper_model", "whisper_transcription_path", "whisper_models_path")


async def _project_local_whisper(scope, audio_path, **kwargs):
    aid = store.attempt("asr", scope, {"model": kwargs["model"]}, "local-whisper")
    try:
        result = await transcribe_local_whisper_chunked(audio_path, **kwargs)
    except (Exception, asyncio.CancelledError):
        store.update_attempt(aid, "failed")
        raise
    store.update_attempt(aid, "succeeded")
    return result


def _resolve_asr_choice(
    engine: str = "",
    model: str = "",
    *,
    require_local_timestamps: bool = False,
) -> tuple[str, str]:
    explicit_engine = str(engine or "").strip().lower()
    requested_model = str(model or "").strip()
    if explicit_engine in ("local_whisper", "bailian"):
        chosen_engine = explicit_engine
    else:
        default_engine = str(store.setting("default_asr_engine", "local_whisper") or "local_whisper").strip().lower()
        chosen_engine = default_engine if default_engine in ("local_whisper", "bailian") else "local_whisper"

    if chosen_engine == "bailian":
        effective_model = requested_model or get_bailian_asr_config(store)["model"]
        if require_local_timestamps:
            meta = bailian_model_meta(effective_model)
            if not (meta["supports_local"] and meta["supports_timestamps"]):
                if explicit_engine == "bailian":
                    raise HTTPException(
                        status_code=400,
                        detail=f"百炼模型 {effective_model} 不支持本地音频词级时间戳对齐，请改选 qwen-audio-3.1-asr-flash 或本地 Whisper",
                    )
                _, w_model = _whisper_configuration()
                return "local_whisper", w_model
        return "bailian", effective_model

    _, w_model = _whisper_configuration(model_override=requested_model)
    return "local_whisper", w_model


async def _transcribe_local_audio(
    scope: str,
    audio_path: str | Path,
    *,
    asr_engine: str = "",
    asr_model: str = "",
    language: str = "zh",
    token=None,
    progress=None,
    step_cb=None,
    require_timestamps: bool = True,
    record_attempt: bool = True,
) -> dict[str, Any]:
    engine, effective_model = _resolve_asr_choice(
        asr_engine,
        asr_model,
        require_local_timestamps=require_timestamps,
    )
    if engine == "bailian":
        aid = store.attempt("asr", scope, {"model": effective_model}, "bailian-asr") if (record_attempt and scope) else ""
        try:
            result = await transcribe_bailian_local_file(
                store,
                audio_path,
                model=effective_model,
                language=language or "zh",
                token=token,
                progress=progress,
                step_cb=step_cb,
                require_timestamps=require_timestamps,
            )
        except (Exception, asyncio.CancelledError):
            if aid:
                store.update_attempt(aid, "failed")
            raise
        if aid:
            dur_us = int(result.get("duration_us") or 0)
            usage = result.get("usage") if isinstance(result.get("usage"), dict) else None
            store.update_attempt(
                aid,
                "succeeded",
                usage=usage or None,
                billing_usage={"duration_us": dur_us} if dur_us > 0 else None,
            )
            result["attempt_id"] = aid
        return result

    whisper_url, _ = _whisper_configuration()
    if record_attempt and scope:
        return await _project_local_whisper(
            scope,
            audio_path,
            base_url=whisper_url,
            transcription_path=_whisper_transcription_path(),
            model=effective_model,
            language=language or "zh",
            token=token,
            progress=progress,
            step_cb=step_cb,
        )
    return await transcribe_local_whisper_chunked(
        audio_path,
        base_url=whisper_url,
        transcription_path=_whisper_transcription_path(),
        model=effective_model,
        language=language or "zh",
        token=token,
        progress=progress,
        step_cb=step_cb,
    )


def _whisper_transcription_path() -> str:
    return str(store.setting("whisper_transcription_path", "") or DEFAULT_WHISPER_TRANSCRIPTION_PATH)


def _whisper_service_path(value, default):
    path = str(value or "").strip() or default
    if not path.startswith("/") or path.startswith("//") or any(char in path for char in "\\?#") or any(char.isspace() for char in path):
        raise HTTPException(status_code=400, detail="Whisper 请求路径须以单个 / 开头，例如 /v1/audio/transcriptions")
    return path


def _whisper_service_url(value):
    url = str(value or "").strip() or DEFAULT_WHISPER_URL
    if "://" not in url:
        url = "http://" + url
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(status_code=400, detail="请填写 Whisper 服务地址，例如 http://127.0.0.1:8000")
    return url.rstrip("/")


def _whisper_configuration(
    *, saved: dict[str, Any] | None = None, model_override: str = ""
) -> tuple[str, str]:
    settings = store.read_settings(*_WHISPER_SETTING_KEYS) if saved is None else saved
    return (
        str(settings.get("whisper_url") or DEFAULT_WHISPER_URL),
        str(model_override or settings.get("whisper_model") or DEFAULT_WHISPER_MODEL),
    )


@app.get("/api/whisper/health")
async def api_whisper_health() -> dict[str, Any]:
    url, _ = _whisper_configuration()
    return await _whisper_health_payload(url, str(store.setting("whisper_models_path", "") or DEFAULT_WHISPER_MODELS_PATH))


@app.post("/api/whisper/health")
async def api_probe_whisper(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _whisper_health_payload(
        _whisper_service_url(payload.get("whisper_url")),
        _whisper_service_path(payload.get("whisper_models_path"), DEFAULT_WHISPER_MODELS_PATH),
    )


async def _whisper_health_payload(url, models_path):
    try:
        res = await check_whisper_server(url, models_path)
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


def _subtitle_calibration_profile(profile_id: str, model: str) -> dict[str, Any]:
    profile_id, model = profile_id.strip(), model.strip()
    if not profile_id and "::" in model:
        profile_id, model = (part.strip() for part in model.split("::", 1))
    config = get_profile_by_id(profile_id, "llm") if profile_id else get_profile("llm")
    if model:
        config["model"] = model
    return config


@app.post("/api/whisper/transcribe")
async def api_whisper_transcribe(
    file: UploadFile = File(...),
    asr_engine: str = Form(""),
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
    saved_path = await _archive_uploaded_file(file, store.root / "uploads")
    orig_name = Path(file.filename or saved_path.name).name
    chosen_engine, chosen_model = _resolve_asr_choice(asr_engine, model, require_local_timestamps=True)
    if chosen_engine == "bailian" and not get_bailian_asr_config(store).get("api_key"):
        raise HTTPException(status_code=400, detail="请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")

    async def work(token, update):
        def step_cb(stage: int, pct: int, msg: str) -> None:
            token.check()
            phase = ("prepare_audio", "recognize", "audio_process", "calibrate", "write")[min(stage, 4)]
            update(msg.replace("RTX 3060", "本地服务"), stage=stage, percent=pct, phase=phase)

        asr_result = await _transcribe_local_audio(
            (project_id + "/subtitle-tool-asr") if project_id else "",
            saved_path,
            asr_engine=chosen_engine,
            asr_model=chosen_model,
            language=language or "zh",
            token=token,
            step_cb=step_cb,
            require_timestamps=True,
            record_attempt=bool(project_id),
        )
        token.check()
        protected_terms: list[str] = []
        if project_id:
            try:
                _p = store.load(project_id)
                for _f in ("person_name", "book_name"):
                    _v = str(getattr(_p, _f, "") or "")
                    protected_terms.extend(part for part in re.split(r"[、，,和与及《》\s]+", _v) if len(part) > 1)
            except Exception:
                pass
        cues = build_ruled_cues(
            asr_result,
            max_chars=max(4, min(24, int(max_chars))),
            single_line=bool(single_line),
            strip_punct=bool(strip_punct),
            protected_terms=tuple(protected_terms),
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
            llm_cfg = _subtitle_llm_profile(llm_profile_id.strip(), llm_model.strip())
            cues, cal_changed = await _limited(
                "text", calibrate_cues_llm,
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
            "filename": orig_name, "asr_engine": chosen_engine, "model": chosen_model, "language": language, "max_chars": max_chars,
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

    init_msg = f"准备百炼语音识别（{chosen_model}）…" if chosen_engine == "bailian" else "准备本地 Whisper 语音识别…"
    rec = tasks.submit("whisper_transcribe", work, phase="prepare_audio", initial_message=init_msg)
    return _task_submission(rec)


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
            llm_cfg = _subtitle_llm_profile(llm_profile_id, llm_model)
            new_cues, changed = await _limited(
                "text", calibrate_cues_llm,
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
    return _task_submission(rec)


def _plan_recording_alignment(asr_result: dict, cues: list[dict], shots: list[Shot], *, max_shots: int = 20) -> list[dict]:
    if shots:
        return plan_shot_alignment(asr_result, cues, shots)
    return build_shots_from_cues(asr_result, cues, max_shots=max_shots)


@app.post("/api/whisper/align-preview")
def api_whisper_align_preview(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    project_id = str(payload.get("project_id") or "").strip()
    asr_result = payload.get("asr_result") or {}
    cues = payload.get("cues") or []
    max_shots = int(payload.get("max_shots") or 20)
    proj = _load_project_or_404(project_id)
    create_new = not bool(proj.shots)
    plan = _plan_recording_alignment(asr_result, cues, proj.shots, max_shots=max_shots)
    return {"create_new": create_new, "plan": plan}


_RECORDING_TEXT_FIELDS = ("original_text", "working_text", "storyboard_text_hash", "storyboard_mode")


def _recording_text_snapshot(project: Project) -> dict[str, str]:
    return {field: getattr(project, field) for field in _RECORDING_TEXT_FIELDS}


def _merge_recording_result(
    latest: Project, prepared: Project, original_shots: list[Shot], original_text: dict[str, str]
) -> None:
    if original_shots:
        for target, source, baseline in zip(latest.shots, prepared.shots, original_shots):
            _copy_shot_result(target, source, baseline, AUDIO_RESULT_FIELDS)
    else:
        latest.shots = prepared.shots
    for field, previous in original_text.items():
        value = getattr(prepared, field)
        if value != previous:
            setattr(latest, field, value)


def _alignment_input(project):
    return digest([
        project.original_text, project.working_text,
        [(shot.id, shot.text, shot.source_range, *(getattr(shot, field) for field in AUDIO_RESULT_FIELDS))
         for shot in project.shots],
    ])


def _alignment_source(project, source: str) -> Path | None:
    archived = _managed_file(source, "projects")
    original_dir = (store.project_dir(project) / "audio" / "imported" / "full").resolve()
    if archived and archived.is_relative_to(original_dir):
        return archived
    return _managed_file(source, "uploads")


def _alignment_plan_rows(raw) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list) or any(not isinstance(row, dict) for row in raw):
        raise HTTPException(status_code=400, detail="对齐计划必须为镜头列表")
    return raw


@app.post("/api/whisper/align-apply")
async def api_whisper_align_apply(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    return await _submit_alignment(payload, _alignment_plan_rows(payload.get("plan")))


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


async def _cut_project_recording(project, source, plan, full_text, update):
    return await asyncio.to_thread(
        apply_alignment_plan_to_project,
        project, store.project_dir(project) / "recordings" / uid(),
        source, plan, full_text, _alignment_step_progress(update, len(plan)),
    )


async def _submit_alignment(payload, plan: list[dict[str, Any]], preview_input=None):
    project_id = str(payload.get("project_id") or "").strip()
    src_path = str(payload.get("src_path") or "").strip()
    full_text = str(payload.get("full_text") or "").strip()
    initial = _load_project_or_404(project_id)
    alignment_input = _alignment_input(initial)
    if preview_input and preview_input != alignment_input:
        raise HTTPException(status_code=409, detail="分镜文案、顺序或录音字幕已变化，请重新识别对齐")
    if not preview_input and payload.get("project_updated") and payload["project_updated"] != initial.updated:
        raise bridge.ProjectConflict()
    if not _alignment_source(initial, src_path):
        raise HTTPException(status_code=400, detail="此项目的原始音视频文件不存在，请重新上传识别")
    if not plan:
        raise HTTPException(status_code=400, detail="没有可应用的对齐区间")
    if initial.shots and len(plan) != len(initial.shots):
        raise HTTPException(status_code=400, detail="对齐计划与当前镜头数量不符，请重新预览")
    try:
        source_duration = await asyncio.to_thread(audio_duration, src_path)
    except (OSError, RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="无法读取录音时长，请重新上传识别") from exc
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
        original_text = _recording_text_snapshot(proj)

        applied = await _cut_project_recording(proj, src_path, plan, full_text, update)
        if token.event.is_set():
            bridge.remember_material_inputs(proj)
            bridge.preserve_task_candidate(proj)
            token.check()

        def apply(latest):
            check_input(latest)
            _merge_recording_result(latest, proj, original, original_text)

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
    return _task_submission(rec)


# ─────────────────────────────────────────────────────────────────────────────
# Settings, Profiles, Comment Templates, Prompts
# ─────────────────────────────────────────────────────────────────────────────


_MODEL_PREFERENCE_KINDS = ("llm", "image", "tts")
_LOCAL_PREFERENCE_KEYS = (
    *(key for kind in _MODEL_PREFERENCE_KINDS for key in bridge.model_preference_keys(kind)),
    "draft_root",
    *_WHISPER_SETTING_KEYS,
)
_LOCAL_PREFERENCE_ALIASES = {
    "llm_provider_id": bridge.model_preference_keys("llm")[0],
    "image_provider_id": bridge.model_preference_keys("image")[0],
    "audio_provider_id": bridge.model_preference_keys("tts")[0],
    "jianying_draft_root": "draft_root",
}


def _save_local_preferences(payload: dict[str, Any]) -> None:
    if not any(payload.get(key) is not None for key in (*_LOCAL_PREFERENCE_KEYS, *_LOCAL_PREFERENCE_ALIASES)):
        return

    def edit(saved: dict[str, Any]) -> dict[str, Any]:
        merged = dict(payload)
        for alias, canonical in _LOCAL_PREFERENCE_ALIASES.items():
            found, value = _resolve_alias_value(payload, alias, canonical, saved.get(canonical, ""))
            if found:
                merged[canonical] = value
        return {
            key: str(merged[key]).strip()
            for key in _LOCAL_PREFERENCE_KEYS
            if key in merged and merged[key] is not None
        }

    store.update_settings(tuple(_LOCAL_PREFERENCE_ALIASES.values()), edit)


@app.get("/api/settings/model-costs")
def api_model_cost_settings():
    return store.setting(model_costs.SETTING, model_costs.DEFAULT)


@app.put("/api/settings/model-costs")
def api_save_model_cost_settings(payload: dict[str, Any] = Body(...)):
    try:
        settings = model_costs.validate_settings(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.set_setting(model_costs.SETTING, settings)
    return settings


@app.get("/api/settings")
def api_get_settings() -> dict[str, Any]:
    role_keys = [f"{role}_llm_{suffix}" for role in (*LLM_ROLES, *COPY_REWRITE_ROUND_ROLES)
                 for suffix in ("provider_id", "model")]
    saved = store.read_settings(
        *_LOCAL_PREFERENCE_KEYS, *role_keys, *(f"{kind}_concurrency" for kind in GENERATION_DEFAULTS),
        "asset_library_root", "archive_root", "copy_rewrite_rounds", "copy_strict_wenpp_gate",
        "visible_jianying_options",
        "storyboard_min_shots", "storyboard_max_shots",
    )
    selectable = list_profiles()
    profiles = [sanitize_profile_for_client(p) for p in selectable]
    intake = get_intake_config(store)
    bailian = get_bailian_asr_config(store)

    preferences = {"draft_root": _configured_draft_root(saved.get("draft_root"))}
    for kind in _MODEL_PREFERENCE_KINDS:
        active_key, model_key = bridge.model_preference_keys(kind)
        preferences[active_key], preferences[model_key] = bridge.model_preference_for_client(kind, saved, selectable)
    whisper_url, whisper_model = _whisper_configuration(saved=saved)
    default_asr_engine = str(store.setting("default_asr_engine", "local_whisper") or "local_whisper")
    visual_assets = asset_choices(saved.get("asset_library_root", ""))
    visible_options = _visible_jianying_options(saved)
    jianying_options = _jianying_options(visible_options)
    base_fonts = jianying_options["subtitle_fonts"]
    seen_font_vals = {item["value"] for item in base_fonts}
    merged_fonts = list(base_fonts) + [item for item in visual_assets.get("fonts", []) if item.get("value") not in seen_font_vals]
    return {
        **preferences,
        **{alias: preferences[canonical] for alias, canonical in _LOCAL_PREFERENCE_ALIASES.items()},
        "whisper_url": whisper_url,
        "whisper_model": whisper_model,
        "whisper_transcription_path": saved.get("whisper_transcription_path") or DEFAULT_WHISPER_TRANSCRIPTION_PATH,
        "whisper_models_path": saved.get("whisper_models_path") or DEFAULT_WHISPER_MODELS_PATH,
        "default_asr_engine": default_asr_engine,
        "whisper_models": [{"label": label, "value": value} for label, value in WHISPER_MODEL_PRESETS],
        "bailian_asr_model": bailian.get("model", DEFAULT_BAILIAN_ASR_MODEL),
        "bailian_asr_base_url": bailian.get("base_url", DEFAULT_BAILIAN_BASE_URL),
        "bailian_asr_models": [dict(item) for item in BAILIAN_ASR_MODELS],
        "intake_vision_model": store.setting("intake_vision_model", ""),
        "intake_ai_calibrate": bool(store.setting("intake_ai_calibrate", default_asr_engine == "local_whisper")),
        "comment_guide_categories": COMMENT_GUIDE_CATEGORIES,
        "jianying_assets": visual_assets,
        **{key: saved.get(key, "") for key in role_keys},
        "copy_rewrite_rounds": _configured_copy_rewrite_rounds(saved),
        "storyboard_min_shots": saved.get("storyboard_min_shots") or "",
        "storyboard_max_shots": saved.get("storyboard_max_shots") or "",
        "copy_strict_wenpp_gate": _copy_strict_wenpp_gate_enabled(saved),
        **{f"{kind}_concurrency": _generation_limit(kind, saved) for kind in GENERATION_DEFAULTS},
        "archive_root": saved.get("archive_root", ""),
        "default_archive_root": str(_default_archive_root()),
        "storage": api_data_directory(),
        "profiles": profiles,
        "providers": profiles,
        "comment_templates": _load_all_comment_templates(),
        "jianying_presets": _load_jianying_presets(),
        **_cover_style_catalog(),
        "cover_style_tracks": [{"key": key, "name": entry[0]} for key, entry in CATEGORIES.items()],
        "all_jianying_animations": _all_pyjy_animation_catalog(),
        "visible_jianying_options": visible_options,
        **jianying_options,
        "subtitle_fonts": merged_fonts,
        "voice_options": _load_voice_options(),
        "llm_choices": llm_choices_for_client(profiles),
        "intake_config": {
            "has_hhm_key": bool(intake.get("hhm_key")),
            "has_doubao_key": bool(intake.get("doubao_key")),
            "has_bailian_key": bool(bailian.get("api_key")),
            "hhm_endpoint": intake.get("hhm_endpoint", ""),
            "doubao_resource": intake.get("doubao_resource", ""),
            "doubao_submit": intake.get("doubao_submit", ""),
            "doubao_query": intake.get("doubao_query", ""),
            "bailian_base_url": bailian.get("base_url", DEFAULT_BAILIAN_BASE_URL),
            "bailian_model": bailian.get("model", DEFAULT_BAILIAN_ASR_MODEL),
        },
        "henghengmao_base_url": intake.get("hhm_endpoint", ""),
        "doubao_asr_resource_id": intake.get("doubao_resource", ""),
    }


def _load_voice_options() -> list[dict[str, str]]:
    from app.hanghai_voices import HANGHAI_VOICES
    labels: dict[str, str] = {}
    for name, voice_id in HANGHAI_VOICES:
        labels.setdefault(voice_id, f"{name}（原项目推荐）")

    cloned = store.setting("cloned_voices", [])
    for item in cloned if isinstance(cloned, list) else ():
        raw_id = item.get("voice_id") if isinstance(item, dict) else None
        if not raw_id or type(raw_id) not in (str, int, float):
            continue
        if isinstance(raw_id, float) and not math.isfinite(raw_id):
            continue
        voice_id = str(raw_id).strip()
        if voice_id:
            labels.setdefault(voice_id, f"{item.get('name') or voice_id}（克隆音色）")
    for label, vid in (
        ("青涩男声（MiniMax 默认）", "male-qn-qingse"),
        ("精英男声（MiniMax）", "male-qn-jingying"),
        ("成熟女声（MiniMax）", "female-yujie"),
        ("甜美女声（MiniMax）", "female-shaonv"),
        ("播音女声（豆包）", "zh_female_vv_uranus_bigtts"),
    ):
        labels.setdefault(vid, label)
    return [{"label": label, "value": voice_id} for voice_id, label in labels.items()]


@app.get("/api/settings/jianying-presets")
def api_get_jianying_presets() -> dict[str, Any]:
    return {
        "presets": _load_jianying_presets(),
        **_jianying_options(),
    }


@app.put("/api/settings/jianying-presets")
def api_save_jianying_presets(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    presets = payload.get("presets")
    if not isinstance(presets, list):
        raise HTTPException(status_code=400, detail="presets 必须是数组")
    cleaned = []
    for item in presets:
        if not isinstance(item, dict) or not str(item.get("name") or "").strip():
            continue
        try:
            preset = _normalize_jianying_preset(item)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not preset.get("id"):
            preset["id"] = f"preset_{uid()[:8]}"
        cleaned.append(preset)
    kept_ids = {str(item.get("id") or "") for item in cleaned}
    default_ids = {str(item.get("id") or "") for item in DEFAULT_JIANYING_PRESETS}
    store.set_setting("deleted_jianying_preset_ids", sorted(default_ids - kept_ids))
    store.set_setting("jianying_presets", cleaned)
    return {"presets": cleaned}


@app.put("/api/settings/jianying-visible-options")
def api_save_jianying_visible_options(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    catalog = _all_pyjy_animation_catalog()
    cleaned: dict[str, list[str]] = {}
    for key in ("group_animations", "text_intros", "text_outros", "text_loops"):
        raw = payload.get(key)
        allowed = {item["value"] for item in catalog.get(key, [])}
        if not isinstance(raw, list):
            cleaned[key] = _visible_jianying_options()[key]
        else:
            seen: set[str] = set()
            cleaned[key] = [
                str(v)
                for v in raw
                if isinstance(v, str) and v in allowed and not (v in seen or seen.add(v))
            ]
    store.set_setting("visible_jianying_options", cleaned)
    return {"visible_jianying_options": cleaned, **_jianying_options()}


@app.post("/api/settings/import-local-keys")
def api_import_local_keys() -> dict[str, Any]:
    bootstrap_local_intake_keys()
    hhm, doubao = _intake_keys()
    return {
        "imported": {"henghengmao": bool(hhm), "doubao": bool(doubao)},
        "settings": api_get_settings(),
    }


@app.get("/api/storage/data-directory")
def api_data_directory():
    return storage_status(bridge.STORAGE_CONFIG, store.root, bool(bridge.DATA_DIR_OVERRIDE))


@app.put("/api/storage/data-directory")
async def api_schedule_data_directory(payload: dict[str, Any] = Body(...)):
    if bridge.DATA_DIR_OVERRIDE:
        raise HTTPException(status_code=409, detail="当前目录由启动参数指定")
    try:
        return schedule_migration(bridge.STORAGE_CONFIG, store.root, payload.get("path"))
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/storage/restart", status_code=202)
async def api_restart_to_migrate():
    if app.state.storage_restarting:
        raise HTTPException(status_code=409, detail="工作台正在重启")
    state = api_data_directory()
    if not state["pending"]:
        raise HTTPException(status_code=400, detail="请先保存待迁移目录")
    restart = getattr(app.state, "restart_backend", None)
    if restart is None:
        raise HTTPException(status_code=409, detail="请用工作台启动程序重启后端以完成迁移")
    if app.state.storage_writes or tasks.has_active():
        raise HTTPException(status_code=409, detail="还有任务正在处理，请完成后再重启迁移")
    app.state.storage_restarting = True
    asyncio.get_running_loop().call_later(0.3, restart)
    return {"restarting": True}


@app.post("/api/system/restart", status_code=202)
async def api_restart_workbench(payload: dict[str, Any] = Body(default_factory=dict)):
    if app.state.storage_restarting:
        raise HTTPException(status_code=409, detail="工作台正在重启中")
    if app.state.storage_writes or tasks.has_active():
        raise HTTPException(status_code=409, detail="当前仍有后台任务正在处理，请等待完成后再重启工作台")
    if payload.get("check_only") is True:
        return {"ok": True, "can_restart": True}
    restart = getattr(app.state, "restart_backend", None)
    if restart is None:
        raise HTTPException(status_code=409, detail="当前启动方式不支持热重启，请通过工作台启动程序重启")
    app.state.storage_restarting = True
    asyncio.get_running_loop().call_later(0.3, restart)
    return {"restarting": True}


@app.put("/api/settings")
def api_put_settings(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    payload = dict(payload)
    if "whisper_url" in payload:
        payload["whisper_url"] = _whisper_service_url(payload["whisper_url"])
    for key, fallback in (("whisper_transcription_path", DEFAULT_WHISPER_TRANSCRIPTION_PATH),
                          ("whisper_models_path", DEFAULT_WHISPER_MODELS_PATH)):
        if key in payload:
            payload[key] = _whisper_service_path(payload[key], fallback)
    intake_in = dict(payload.get("intake_config") or {}) if isinstance(payload.get("intake_config"), dict) else {}
    for flat, nested in (("henghengmao_base_url", "hhm_endpoint"), ("doubao_asr_resource_id", "doubao_resource")):
        if flat in payload:
            intake_in[nested] = payload[flat]
    hhm_key = intake_in.get("hhm_key") or payload.get("henghengmao_api_key")
    doubao_key = intake_in.get("doubao_key") or payload.get("doubao_asr_token")
    bailian_key = intake_in.get("bailian_key") or payload.get("bailian_asr_api_key")
    bailian_base_raw = intake_in.get("bailian_base_url") if "bailian_base_url" in intake_in else payload.get("bailian_asr_base_url")
    bailian_model_raw = intake_in.get("bailian_model") if "bailian_model" in intake_in else payload.get("bailian_asr_model")
    current_intake = get_intake_config(store)
    current_bailian = get_bailian_asr_config(store)
    if bailian_base_raw is not None:
        try:
            bailian_base_clean = normalize_bailian_base_url(bailian_base_raw)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if current_bailian.get("api_key") and not bailian_key and _endpoint_origin(bailian_base_clean) != _endpoint_origin(current_bailian["base_url"]):
            raise HTTPException(status_code=400, detail="修改服务域名时请重新填写该服务的密钥")
    else:
        bailian_base_clean = None
    for field, key, supplied in (("hhm_endpoint", "hhm_key", hhm_key),
                                  ("doubao_submit", "doubao_key", doubao_key),
                                  ("doubao_query", "doubao_key", doubao_key)):
        url = str(intake_in.get(field) or "").strip()
        if url and current_intake.get(key) and not supplied and _endpoint_origin(url) != _endpoint_origin(current_intake[field]):
            raise HTTPException(status_code=400, detail="修改服务域名时请重新填写该服务的密钥")
    merged = dict(payload)
    shot_keys = ("storyboard_min_shots", "storyboard_max_shots")
    if "intake_vision_model" in merged:
        vision_model = str(merged["intake_vision_model"] or "").strip()
        if vision_model and vision_model != store.setting("intake_vision_model", ""):
            try:
                bridge.resolve_model("vision", vision_model)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"封面识别模型不可用：{exc}") from exc
        merged["intake_vision_model"] = vision_model
    if "intake_ai_calibrate" in merged and type(merged["intake_ai_calibrate"]) is not bool:
        raise HTTPException(status_code=400, detail="请选择是否自动校准转写")
    split_defaults = {}
    if any(key in merged for key in shot_keys):
        current = store.read_settings(*shot_keys)
        for key, label in zip(shot_keys, ("AI 分镜最少镜数", "AI 分镜最多镜数")):
            value = merged.get(key, current.get(key))
            split_defaults[key] = "" if value in (None, "") else _integer_setting(value, label, 100)
        if all(split_defaults.values()) and split_defaults[shot_keys[0]] > split_defaults[shot_keys[1]]:
            raise HTTPException(status_code=400, detail="AI 分镜最少镜数不能大于最多镜数")
    for directory_key in ("archive_root", "asset_library_root"):
        if directory_key in merged:
            merged[directory_key] = _archive_root_setting(merged[directory_key])
    concurrency = {f"{kind}_concurrency": _integer_setting(
        merged[f"{kind}_concurrency"], label, MAX_GENERATION_CONCURRENCY
    ) for kind, label in (("text", "文本并发数"), ("image", "生图并发数"), ("tts", "配音并发数")) if f"{kind}_concurrency" in merged}
    for role in (*LLM_ROLES, *COPY_REWRITE_ROUND_ROLES):
        provider_key, model_key = f"{role}_llm_provider_id", f"{role}_llm_model"
        if provider_key not in merged and model_key not in merged:
            continue
        provider = str(merged.get(provider_key, store.setting(provider_key, "")) or "").strip()
        model = str(merged.get(model_key, store.setting(model_key, "")) or "").strip()
        if provider:
            if not model:
                raise HTTPException(status_code=400, detail="请选择供应商已启用的 LLM 模型")
            try:
                bridge.resolve_model("llm", f"{provider}::{model}")
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        merged.update({provider_key: provider, model_key: model if provider else ""})
    _save_local_preferences(payload)
    store.write_settings(concurrency)
    if split_defaults:
        store.write_settings(split_defaults)
    for key in (
        *(f"{role}_llm_{suffix}" for role in (*LLM_ROLES, *COPY_REWRITE_ROUND_ROLES) for suffix in ("provider_id", "model")),
        "archive_root",
        "asset_library_root",
    ):
        if key in merged and merged[key] is not None:
            store.set_setting(key, str(merged[key]).strip())
    if "default_asr_engine" in merged and merged["default_asr_engine"] is not None:
        asr_val = str(merged["default_asr_engine"]).strip().lower()
        store.set_setting("default_asr_engine", asr_val if asr_val in ("local_whisper", "doubao", "bailian") else "local_whisper")
    for key in ("intake_vision_model", "intake_ai_calibrate"):
        if key in merged:
            store.set_setting(key, merged[key])
    if "copy_rewrite_rounds" in merged and merged["copy_rewrite_rounds"] is not None:
        rounds_val = "4" if str(merged["copy_rewrite_rounds"]).strip() == "4" else "3"
        store.set_setting("copy_rewrite_rounds", rounds_val)
    if "copy_strict_wenpp_gate" in merged and merged["copy_strict_wenpp_gate"] is not None:
        gate_val = "true" if str(merged["copy_strict_wenpp_gate"]).strip().lower() in ("1", "true", "yes", "on") else "false"
        store.set_setting("copy_strict_wenpp_gate", gate_val)
    save_intake_config(
        store,
        hhm_key=hhm_key,
        hhm_endpoint=intake_in.get("hhm_endpoint"),
        doubao_key=doubao_key,
        doubao_resource=intake_in.get("doubao_resource"),
        doubao_submit=intake_in.get("doubao_submit"),
        doubao_query=intake_in.get("doubao_query"),
    )
    save_bailian_asr_config(
        store,
        api_key=bailian_key,
        base_url=bailian_base_clean,
        model=bailian_model_raw,
    )
    if "asset_library_root" in merged:
        enable_cached_fonts(merged["asset_library_root"])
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
    new_id = str(payload.get("id") or f"custom-{uid()[:8]}").strip()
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
    with bridge.edit_profile_registry() as (profiles, _):
        if any(existing.get("id") == new_id for existing in profiles):
            raise HTTPException(status_code=400, detail="配置 ID 已存在")
        if api_key:
            Secrets.set(profile["secret_ref"], api_key)
        profiles.append(profile)
    return {"profile": sanitize_profile_for_client(profile)}


@app.put("/api/settings/profiles/{pid}")
def api_update_profile(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    with bridge.edit_profile_registry() as (profiles, _):
        target = next((p for p in profiles if p.get("id") == pid), None)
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
    return {"profile": sanitize_profile_for_client(target)}


@app.delete("/api/settings/profiles/{pid}")
def api_delete_profile(pid: str) -> dict[str, Any]:
    if not bridge.remove_profile(pid):
        raise HTTPException(status_code=404, detail="API 配置不存在")
    return {"ok": True}


@app.post("/api/settings/profiles/{pid}/fetch-models")
async def api_fetch_profile_models(pid: str) -> dict[str, Any]:
    try:
        profile = get_profile_by_id(pid)
        api = API(store, profile, bridge.CancelToken())
        models = await api.list_models()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not await asyncio.to_thread(bridge.save_discovered_models, profile, models):
        raise HTTPException(status_code=409, detail="供应商连接配置已变更，请重新拉取模型列表")
    return {"models": models}


@app.put("/api/settings/comment-templates")
def api_save_comment_templates(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    templates = payload.get("templates")
    if not isinstance(templates, list):
        raise HTTPException(status_code=400, detail="templates 必须是数组")
    cleaned = []
    for item in templates:
        if not isinstance(item, dict):
            continue
        fields = _comment_template_fields(item)
        if all(fields.values()):
            cleaned.append({"id": str(item.get("id") or "").strip() or uid(), **fields})
    store.replace_comment_templates(cleaned)
    return {"comment_templates": cleaned}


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
        "preview_image": str(style.get("preview_image") or "").strip(),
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
    catalog = prompts.prompt_catalog()
    custom_styles = [s for s in (store.setting("custom_styles", []) or []) if isinstance(s, dict)]
    custom_by_id = {str(s.get("id") or ""): s for s in custom_styles if s.get("id")}
    prompt_list: list[dict[str, Any]] = []
    for pid, item in catalog.items():
        if not isinstance(item, dict):
            continue
        raw_text = str(item.get("raw_text") or "")
        title = str(item.get("name") or item.get("title") or f"提示词 #{pid}")
        meta = _classify_prompt_metadata(str(pid), title)
        if str(pid) == "reference-image-analysis":
            meta.update(prompt_group="other", prompt_group_label="参考图解析")
        if item.get("studio_rewrite_template"):
            meta.update(prompt_group="copy_rewrite", prompt_group_label="文案二创", track_labels=["全赛道通用"])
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

    prompt_list.insert(
        0,
        {
            "id": copy_pipeline.BUILTIN_STORYTELLER_PROMPT_ID,
            "name": "华夏山河说书人（V5.2 深度二创）",
            "title": "华夏山河说书人（V5.2 深度二创）",
            "kind": "prompt",
            "category": "prompt",
            "prompt_group": "copy_rewrite",
            "prompt_group_label": "文案二创",
            "track_keys": [],
            "track_labels": ["全赛道通用", "内置推荐"],
            "studio_rewrite_template": True,
            "description": "沉稳北方白话 · 纪录片画面感 · 去AI味去营销",
            "content": copy_pipeline.STORYTELLER_V52_PERSONA,
            "raw_text": copy_pipeline.STORYTELLER_V52_PERSONA,
        },
    )

    return {
        "prompts": prompt_list,
        "styles": merged_styles,
        "tracks": list(STUDIO_TRACKS),
    }


@app.post("/api/prompts/{pid}/analyze-image")
async def api_analyze_reference_image(pid: str, file: UploadFile = File(...), vision_model: str = Form(...)):
    if pid != "reference-image-analysis":
        raise HTTPException(status_code=404, detail="找不到参考图解析提示词")
    raw = await file.read(8 * 1024 * 1024 + 1)
    mime = file.content_type
    if not raw or len(raw) > 8 * 1024 * 1024 or mime not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(status_code=400, detail="请选择不超过 8 MB 的 JPG、PNG 或 WebP 图片")
    cfg = bridge.resolve_model("vision", vision_model)
    if cfg.get("provider") != "openai":
        raise HTTPException(status_code=400, detail="请选择支持 OpenAI 图文协议的视觉模型")
    system = prompts.get(pid)
    image_url = f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"

    async def work(token, update):
        update("正在解析参考图…", phase="recognize")
        api = API(store, cfg, token)
        answer = await _limited("text", api.request, "POST", "chat/completions", json={
            "model": cfg["model"], "temperature": 0.1,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": [
                    {"type": "text", "text": "请按模板解析这张参考图。"},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ]},
            ],
        })
        content = str((((answer.get("choices") or [{}])[0]).get("message") or {}).get("content") or "").strip()
        if not content:
            raise ValueError("视觉模型没有返回解析结果")
        return {"text": content}

    task = tasks.submit("reference_image_analysis", work, initial_message="正在解析参考图…")
    return {"task_id": task["id"], "status": task["status"]}


def _edit_prompt_style(saved, pid: str, payload: dict[str, Any]):
    custom_styles = [style for style in (saved or []) if isinstance(style, dict)]
    base_style = next((style for style in prompts.styles if str(style.get("id") or "") == pid), {"id": pid})
    existing = next((style for style in custom_styles if str(style.get("id") or "") == pid), None)
    merged = {**base_style, **(existing or {})}
    for field in ("name", "description", "tag", "shortName", "prefix", "suffix", "negativePrompt", "preview_image"):
        if field in payload and payload[field] is not None:
            merged[field] = str(payload[field])
    if "content" in payload and not any(k in payload for k in ("prefix", "suffix", "negativePrompt")):
        merged["prefix"] = str(payload["content"])
    if existing is not None:
        existing.update(merged)
    else:
        custom_styles.append(merged)
    return merged, custom_styles


def _edit_prompt_override(saved, pid: str, payload: dict[str, Any]):
    overrides = saved if isinstance(saved, dict) else {}
    entry = dict(overrides.get(pid, {}))
    for field in ("raw_text", "content", "prompt"):
        if field in payload:
            entry["raw_text"] = str(payload[field])
            break
    if "name" in payload:
        entry["name"] = str(payload["name"])
    if payload.get("studio_rewrite_template") is True and str(pid) not in prompts.builtin_data:
        entry["studio_rewrite_template"] = True
    overrides[pid] = entry
    item = {**prompts.builtin_data.get(pid, {}), **entry}
    return item, overrides


@app.put("/api/prompts/{pid}")
def api_update_prompt(pid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    builtin_style_ids = {str(style.get("id") or "") for style in prompts.styles}
    is_style = payload.get("kind") == "style" or payload.get("category") == "style" or pid in builtin_style_ids
    if is_style:
        style = store.update_prompt_asset("style", pid, lambda saved: _edit_prompt_style(saved, pid, payload))
        return {"style": _serialize_style_item(style, is_custom=True)}
    prompt = store.update_prompt_asset("prompt", pid, lambda saved: _edit_prompt_override(saved, pid, payload))
    return {"prompt": prompt}


@app.get("/api/prompts/{pid}/versions")
def api_prompt_versions(pid: str, kind: str = Query("prompt")):
    if kind not in {"prompt", "style"}:
        raise HTTPException(status_code=400, detail="未知版本类型")
    return {"versions": store.prompt_history(kind, pid)}


@app.post("/api/styles")
def api_create_visual_style(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    prefix = str(payload.get("prefix") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写视觉画风名称")
    if not prefix:
        raise HTTPException(status_code=400, detail="请填写正向提示词前缀")
    sid = str(payload.get("id") or "").strip() or f"custom_{uid()[:8]}"
    style = store.update_prompt_asset("style", sid, lambda saved: _edit_prompt_style(saved, sid, {
        "name": name,
        "shortName": str(payload.get("shortName") or name).strip()[:16],
        "tag": str(payload.get("tag") or "自定义").strip()[:20],
        "description": str(payload.get("description") or "").strip(),
        "prefix": prefix,
        "suffix": str(payload.get("suffix") or "").strip(),
        "negativePrompt": str(payload.get("negativePrompt") or "").strip(),
        "preview_image": str(payload.get("preview_image") or "").strip(),
    }))
    return {"style": _serialize_style_item(style, is_custom=True)}


@app.put("/api/styles/{style_id}")
def api_update_visual_style(style_id: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    prefix = str(payload.get("prefix") or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="请填写视觉画风名称")
    if not prefix:
        raise HTTPException(status_code=400, detail="请填写正向提示词前缀")
    style = store.update_prompt_asset("style", style_id, lambda saved: _edit_prompt_style(saved, style_id, {
        "name": name,
        "shortName": str(payload.get("shortName") or name).strip()[:16],
        "tag": str(payload.get("tag") or "自定义").strip()[:20],
        "description": str(payload.get("description") or "").strip(),
        "prefix": prefix,
        "suffix": str(payload.get("suffix") or "").strip(),
        "negativePrompt": str(payload.get("negativePrompt") or "").strip(),
        "preview_image": str(payload.get("preview_image") or "").strip(),
    }))
    return {"style": _serialize_style_item(style, is_custom=True)}


@app.delete("/api/styles/{style_id}")
def api_delete_visual_style(style_id: str) -> dict[str, Any]:
    custom_styles = [s for s in (store.setting("custom_styles", []) or []) if isinstance(s, dict)]
    next_styles = [s for s in custom_styles if str(s.get("id") or "") != style_id]
    if len(next_styles) == len(custom_styles):
        raise HTTPException(status_code=404, detail="未找到可删除的自定义画风")
    store.set_setting("custom_styles", next_styles)
    return {"ok": True}


@app.get("/api/cover-styles")
def api_list_cover_styles() -> dict[str, Any]:
    return _cover_style_catalog()


def _normalize_cover_import(row, location, *, title):
    common = {"key", "name", "demo_ref"}
    allowed = common | ({"prompt", "typeset_preset"} if title else {
        "description", "summary", "negative_prompt", "title_wrap", "title_max_lines", "inherit_project_style",
    })
    if not isinstance(row, dict):
        raise HTTPException(status_code=400, detail=f"{location} 应为一个对象")
    if extra := row.keys() - allowed:
        raise HTTPException(status_code=400, detail=f"{location} 含未知字段：{', '.join(sorted(extra))}")

    def field(name, limit, *, required=False):
        value = row.get(name, "")
        if not isinstance(value, str) or (required and not value.strip()) or len(value.strip()) > limit:
            raise HTTPException(status_code=400, detail=f"{location} 的 {name} 需为{'非空' if required else ''}字符串，最多 {limit} 字符")
        return value.strip()

    key = field("key", 64, required=True)
    if not re.fullmatch(r"[a-z][a-z0-9_-]{2,63}", key):
        raise HTTPException(status_code=400, detail=f"{location} 的 key 须以小写英文字母开头，使用 3–64 个小写字母、数字、连字符或下划线")
    entry = {"key": key, "name": field("name", 32, required=True)}
    if demo := field("demo_ref", 20):
        if demo not in COVER_DEMO_REFS:
            raise HTTPException(status_code=400, detail=f"{location} 引用了未知的内置示例 {demo}")
        entry["demo_ref"] = demo
    if title:
        preset = field("typeset_preset", 12) or "t7"
        if preset not in {item["key"] for item in COVER_TITLE_STYLES if item["key"] != "legacy"}:
            raise HTTPException(status_code=400, detail=f"{location} 的本地排字预设必须是 t1–t8")
        return {**entry, "prompt": field("prompt", 1200, required=True), "typeset_preset": preset}

    wrap = field("title_wrap", 12) or "auto"
    lines = row.get("title_max_lines", 2)
    inherit = row.get("inherit_project_style", False)
    if wrap not in {"auto", "preserve", "legacy"} or type(lines) is not int or lines not in {2, 3} or type(inherit) is not bool:
        raise HTTPException(status_code=400, detail=f"{location} 的换行规则、最大行数或继承项目画风设置无效")
    return {**entry, "description": field("description", 600, required=True),
            "summary": field("summary", 60), "negative_prompt": field("negative_prompt", 600),
            "title_wrap": wrap, "title_max_lines": lines, "inherit_project_style": inherit}


@app.post("/api/cover-styles/import")
def api_import_cover_styles(payload: dict[str, Any] = Body(...)):
    if type(payload.get("schema_version")) is not int or payload["schema_version"] != 1:
        raise HTTPException(status_code=400, detail="模板 schema_version 须为 1")
    if payload.keys() - {"schema_version", "cover_styles", "title_styles"}:
        raise HTTPException(status_code=400, detail="模板顶层只接受 schema_version、cover_styles 和 title_styles")
    libraries = {
        "cover_styles": ("custom_cover_styles", cover_style_options()),
        "title_styles": ("custom_cover_title_styles", COVER_TITLE_STYLES),
    }
    parsed = {}
    for group, (_, builtins) in libraries.items():
        raw = payload.get(group, [])
        if not isinstance(raw, list) or len(raw) > 100:
            raise HTTPException(status_code=400, detail=f"{group} 每批最多 100 项")
        entries = [_normalize_cover_import(row, f"{group} 第 {index} 项", title=group == "title_styles")
                   for index, row in enumerate(raw, 1)]
        keys = {entry["key"] for entry in entries}
        if len(keys) != len(entries):
            raise HTTPException(status_code=400, detail=f"{group} 的 key 有重复")
        reserved = keys & {entry["key"] for entry in builtins}
        if reserved:
            raise HTTPException(status_code=409, detail=f"内置风格不能由模板覆盖：{', '.join(sorted(reserved))}")
        parsed[group] = entries
    if not any(parsed.values()):
        raise HTTPException(status_code=400, detail="模板里没有可导入的风格")
    counts = {group: {"added": 0, "unchanged": 0} for group in libraries}

    def merge(current):
        merged = {}
        for group, (setting, _) in libraries.items():
            saved = list(current.get(setting, []))
            by_key = {entry["key"]: entry for entry in saved if isinstance(entry, dict) and "key" in entry}
            for entry in parsed[group]:
                existing = by_key.get(entry["key"])
                if existing is None:
                    saved.append(entry)
                    counts[group]["added"] += 1
                elif all(existing.get(key) == value for key, value in entry.items()) and existing.get("demo_ref", "") == entry.get("demo_ref", ""):
                    counts[group]["unchanged"] += 1
                else:
                    raise HTTPException(status_code=409, detail=f"{group} 的 {entry['key']} 已被不同配置使用，请修改编号后再导入")
            merged[setting] = saved
        return merged

    store.update_settings(tuple(setting for setting, _ in libraries.values()), merge)
    return {"summary": counts}


@app.post("/api/cover-title-styles")
def api_create_cover_title_style(payload: dict[str, Any] = Body(...)):
    entry = {**payload, "key": payload.get("key") or f"title_{uid()[:12]}"}
    result = api_import_cover_styles({"schema_version": 1, "title_styles": [entry]})
    return {"summary": result["summary"], "cover_title_styles": _cover_style_catalog()["cover_title_styles"]}


@app.put("/api/cover-styles/default")
def api_set_default_cover_style(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    key = str(payload.get("key") or "").strip()

    def save(current):
        if not any(style["key"] == key for style in _cover_style_catalog(current)["cover_styles"]):
            raise HTTPException(status_code=400, detail="请选择有效的封面风格")
        return {"default_cover_style": key}

    store.update_settings(_COVER_STYLE_SETTINGS, save)
    return {"default_cover_style": key}


@app.put("/api/cover-styles/order")
def api_set_cover_style_order(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    keys = payload.get("keys")
    if not isinstance(keys, list) or any(not isinstance(key, str) or not key.strip() for key in keys):
        raise HTTPException(status_code=400, detail="请提供有效的封面风格顺序列表")

    def save(current):
        catalog = _cover_style_catalog(current)
        existing_keys = [item["key"] for item in catalog["cover_styles"]]
        existing_set = set(existing_keys)
        deduped = list(dict.fromkeys(key.strip() for key in keys))
        if any(key not in existing_set for key in deduped):
            raise HTTPException(status_code=400, detail="排序列表中包含不存在的封面风格")
        remaining = [key for key in existing_keys if key not in set(deduped)]
        return {"cover_style_order": [*deduped, *remaining]}

    store.update_settings(_COVER_STYLE_SETTINGS, save)
    catalog = _cover_style_catalog()
    return {"cover_style_order": catalog["cover_style_order"], "cover_styles": catalog["cover_styles"]}


@app.put("/api/cover-styles/{key}/visibility")
def api_set_cover_style_visibility(key: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    raw_hidden = payload.get("hidden")
    if type(raw_hidden) is not bool:
        raise HTTPException(status_code=400, detail="请提供布尔值 hidden")

    def save(current):
        catalog = _cover_style_catalog(current)
        existing_keys = [item["key"] for item in catalog["cover_styles"]]
        if key not in existing_keys:
            raise HTTPException(status_code=404, detail="封面画风已删除或不存在")
        existing_set = set(existing_keys)
        hidden_list = [k for k in (current.get("hidden_cover_styles") or []) if isinstance(k, str) and k in existing_set and k != key]
        if raw_hidden:
            hidden_list.append(key)
        return {"hidden_cover_styles": list(dict.fromkeys(hidden_list))}

    store.update_settings(_COVER_STYLE_SETTINGS, save)
    catalog = _cover_style_catalog()
    return {
        "key": key,
        "hidden": raw_hidden,
        "hidden_cover_styles": catalog["hidden_cover_styles"],
        "cover_styles": catalog["cover_styles"],
        "default_cover_style": catalog["default_cover_style"],
    }


@app.put("/api/cover-styles/pools")
def api_set_cover_style_pools(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    def validate(raw, known):
        if not isinstance(raw, dict) or raw.keys() - known.keys():
            raise HTTPException(status_code=400, detail="封面默认风格配置无效")
        result = {}
        for kind, keys in raw.items():
            if not isinstance(keys, list) or any(not isinstance(key, str) or key not in known[kind] for key in keys):
                raise HTTPException(status_code=400, detail="请选择现有封面画风或标题风格")
            result[kind] = list(dict.fromkeys(keys))
        return result

    tracks = payload.get("tracks", {})
    if not isinstance(tracks, dict) or tracks.keys() - CATEGORIES.keys():
        raise HTTPException(status_code=400, detail="内容赛道无效")

    def save(current):
        catalog = _cover_style_catalog(current)
        known = {"visual": {style["key"] for style in catalog["cover_styles"]},
                 "title": {style["key"] for style in catalog["cover_title_styles"]}}
        return {"cover_style_pools": {"default": validate(payload.get("default", {}), known),
                                      "tracks": {key: validate(value, known) for key, value in tracks.items()}}}

    store.update_settings(_COVER_STYLE_SETTINGS, save)
    return {"cover_style_pools": store.setting("cover_style_pools", {})}


def _cover_style_fields(payload, key):
    existing = next((style for style in _cover_style_catalog()["cover_styles"] if style["key"] == key), {})
    wrap = payload.get("title_wrap", existing.get("title_wrap", "legacy"))
    lines = payload.get("title_max_lines", existing.get("title_max_lines", 2))
    inherit = payload.get("inherit_project_style", existing.get("inherit_project_style", key != "monochrome_gold"))
    if wrap not in ("legacy", "auto", "preserve") or type(lines) is not int or lines not in (2, 3) or type(inherit) is not bool:
        raise HTTPException(status_code=400, detail="封面换行或画风继承设置无效")
    result = {
        "negative_prompt": str(payload.get("negative_prompt", existing.get("negative_prompt", "")) or "").strip()[:600],
        "typography": str(payload.get("typography", existing.get("typography", "")) or "").strip()[:600],
        "typeset_preset": existing.get("typeset_preset", ""),
        "title_wrap": wrap, "title_max_lines": lines, "inherit_project_style": inherit,
    }
    if existing.get("demo_ref"):
        result["demo_ref"] = existing["demo_ref"]
    return result


def _write_custom_cover_style(entry, *, updating=False):
    def merge(current):
        if (entry["key"] in (current.get("removed_cover_styles") or {}).get("visual", [])
                or updating and not any(item["key"] == entry["key"] for item in _cover_style_catalog(current)["cover_styles"])):
            raise HTTPException(status_code=404, detail="封面画风已删除或不存在")
        styles = [style for style in (current.get("custom_cover_styles") or [])
                  if isinstance(style, dict) and style.get("key") != entry["key"]]
        return {"custom_cover_styles": [*styles, entry]}

    store.update_settings(_COVER_STYLE_SETTINGS, merge)


@app.post("/api/cover-styles")
def api_create_cover_style(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    if not name or not description:
        raise HTTPException(status_code=400, detail="请填写封面风格名称和描述")
    key = str(payload.get("key") or "").strip() or f"custom_{uid()[:8]}"
    entry = {
        "key": key,
        "name": name[:32],
        "summary": summary[:60],
        "description": description[:600],
        "preview_image": str(payload.get("preview_image") or "").strip(),
        **_cover_style_fields(payload, key),
    }
    _write_custom_cover_style(entry)
    return {"cover_style": {**entry, "is_custom": True}, "cover_styles": _cover_style_catalog()["cover_styles"]}


@app.put("/api/cover-styles/{key}")
def api_update_cover_style(key: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    description = str(payload.get("description") or "").strip()
    summary = str(payload.get("summary") or "").strip()
    if not name or not description:
        raise HTTPException(status_code=400, detail="请填写封面风格名称和描述")
    entry = {
        "key": key,
        "name": name[:32],
        "summary": summary[:60],
        "description": description[:600],
        "preview_image": str(payload.get("preview_image") or "").strip(),
        **_cover_style_fields(payload, key),
    }
    _write_custom_cover_style(entry, updating=True)
    return {"cover_style": {**entry, "is_custom": True}, "cover_styles": _cover_style_catalog()["cover_styles"]}


@app.delete("/api/cover-styles/{key}")
def api_delete_cover_style(key: str) -> dict[str, Any]:
    return _delete_cover_style(key, "visual")


@app.delete("/api/cover-title-styles/{key}")
def api_delete_cover_title_style(key: str) -> dict[str, Any]:
    return _delete_cover_style(key, "title")


def _delete_cover_style(key, kind):
    catalog_key = "cover_styles" if kind == "visual" else "cover_title_styles"
    custom_key = "custom_" + catalog_key
    builtins = cover_style_options() if kind == "visual" else COVER_TITLE_STYLES

    def remove(current):
        catalog = _cover_style_catalog(current)
        if not any(item["key"] == key for item in catalog[catalog_key]):
            raise HTTPException(status_code=404, detail="风格已删除或不存在")
        changes = {custom_key: [item for item in (current.get(custom_key) or [])
                                if not isinstance(item, dict) or item.get("key") != key]}
        if any(item["key"] == key for item in builtins):
            removed = current.get("removed_cover_styles") or {}
            changes["removed_cover_styles"] = {**removed, kind: [*removed.get(kind, []), key]}

        def trim(rule):
            return {**rule, kind: [item for item in rule[kind] if item != key]} if kind in rule else rule

        pools = catalog["cover_style_pools"]
        changes["cover_style_pools"] = {"default": trim(pools.get("default", {})),
                                        "tracks": {track: trim(rule) for track, rule in pools.get("tracks", {}).items()}}
        if kind == "visual":
            if key == catalog["default_cover_style"]:
                changes["default_cover_style"] = ""
            if isinstance(current.get("cover_style_order"), list):
                changes["cover_style_order"] = [item for item in current["cover_style_order"] if item != key]
            if isinstance(current.get("hidden_cover_styles"), list):
                changes["hidden_cover_styles"] = [item for item in current["hidden_cover_styles"] if item != key]
        return changes

    store.update_settings(_COVER_STYLE_SETTINGS, remove)
    return {"ok": True, **_cover_style_catalog()}


@app.post("/api/styles/demo-image")
async def api_generate_style_demo_image(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    kind = str(payload.get("kind") or "visual").strip().lower()
    ratio = str(payload.get("ratio") or ("3:4" if kind == "cover" else "9:16")).strip()
    cfg = bridge.resolve_model("image", str(payload.get("model") or ""))
    token = bridge.CancelToken()
    out_dir = store.root / "uploads" / "style-demos"
    if kind == "cover":
        desc = str(payload.get("description") or "").strip()
        if not desc:
            raise HTTPException(status_code=400, detail="请先填写封面风格描述后再生成 Demo 图")
        client = CoverImageAPI(store, cfg, token)
        style_key = str(payload.get("key") or "demo")
        style = CoverStyle(
            key=style_key, name=str(payload.get("name") or "封面风格"), description=desc,
            **{key: value for key, value in _cover_style_fields(payload, style_key).items() if key in CoverStyle._fields},
        )
        _, prompt, neg = _cover_recipe(
            Project(), style, "一位读者在书桌边翻开一本精装书，窗外的灯光照过纸页",
            "总说没空读书？\n每天先读这两页", "从下班后的十分钟开始",
        )
    else:
        prefix = str(payload.get("prefix") or "").strip()
        if not prefix:
            raise HTTPException(status_code=400, detail="请先填写正向提示词前缀后再生成 Demo 图")
        client = API(store, cfg, token)
        suffix = str(payload.get("suffix") or "").strip()
        sample = str(payload.get("sample_prompt") or "温暖午后书房木桌上摊开一本精装书，阳光透过窗棂洒在纸页上，旁边一杯热茶，细腻光影，电影构图").strip()
        prompt = ", ".join(p for p in (prefix, sample, suffix) if p)
        neg = str(payload.get("negativePrompt") or "").strip()
    info = await _limited(
        "image",
        client.image,
        prompt,
        neg,
        ratio,
        "1K",
        out_dir,
        f"style-demo/{kind}/{uid()[:8]}",
        force=True,
    )
    return {"path": info["path"]}


# ─────────────────────────────────────────────────────────────────────────────
# Standalone Lab Endpoints (Image / TTS)
# ─────────────────────────────────────────────────────────────────────────────


@app.get("/api/lab/history/{kind}")
def api_lab_history(kind: str):
    if kind not in {"image", "tts", "subtitle"}:
        raise HTTPException(status_code=404, detail="未知工具")
    items = []
    for entry in store.lab_list(kind, limit=40):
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


def _queue_project_and_shots(args):
    project = _load_project_or_404(args["pid"], track_changes=False) if args.get("pid") else None
    payload = args.get("payload") or {}
    ref = payload.get("shot_ref", payload.get("shot_index"))
    selected = project.shots if project else []
    if project and ref is not None:
        selected = [project.shots[_resolve_shot_index(project, str(ref))]]
    return project, selected


def _queue_fingerprint(kind, args, selection=None):
    project, shots = selection if selection is not None else _queue_project_and_shots(args)
    payload = {key: value for key, value in (args.get("payload") or {}).items()
               if value is not None and key not in {"duplicate_policy", "concurrency", "only_missing", "shot_ref", "shot_index"}}
    if project is None:
        provider_kind = {"lab_image": "image", "lab_tts": "tts"}[kind]
        preferences = store.read_settings(*bridge.model_preference_keys(provider_kind))
        return digest([kind, payload, preferences])
    source = [project.working_text, project.original_text, project.category, project.book_name,
              [(shot.id, shot.text) for shot in shots]]
    if kind == "images":
        override = payload.get("image_prompt")
        if isinstance(override, str) and (not override.strip() or (len(shots) == 1 and override.strip() == shots[0].prompt.strip())):
            payload.pop("image_prompt")
        source += [bridge.material_inputs(project)["image"], [(shot.prompt, shot.reference) for shot in shots]]
    elif kind == "tts":
        source += [bridge.material_inputs(project)["audio"], project.subtitle_max_chars]
    elif kind == "export":
        if not payload.get("draft_root"):
            payload.pop("draft_root", None)
        source += [draft_content_hash(project),
                   store.read_settings("studio_cover:" + project.id, "studio_bgm_playlist:" + project.id,
                                       "studio_visual_assets:" + project.id, "studio_disclaimer_opacity:" + project.id,
                                       "draft_root")]
    elif kind == "cover_generate":
        root = _cover_series_root(project)
        keys = _cover_style_selection(project, payload, root=root)
        source += [bridge.material_inputs(project)["image"], project.cover_title,
                   keys["style_key"], project_style(root, prompts, store)]
    elif kind == "book_recreation":
        source += [
            project.person_name, book_recreation.VERSION, store.project_llm_spec(project.id), _project_llm_models(project),
            store.read_settings("copy_llm_provider_id", "copy_llm_model", "studio_book_recreation:" + project.id),
        ]
    else:
        role = "storyboard" if kind in {"prompts", "split"} else "copy"
        source += [store.project_llm_spec(project.id), _project_llm_models(project),
                   store.read_settings(f"{role}_llm_provider_id", f"{role}_llm_model"),
                   store.setting("prompt_overrides", {})]
        if kind == "split" and (payload.get("mode") or "ai") == "ai":
            source += [project.storyboard_shot_min_chars, project.storyboard_shot_max_chars,
                       store.read_settings("storyboard_min_shots", "storyboard_max_shots")]
    return digest([kind, project.id, payload, source])


def _prepare_queue_request(kind, args):
    selection = _queue_project_and_shots(args)
    project, shots = selection
    outputs = {}
    if kind in {"images", "tts"}:
        attribute = "image" if kind == "images" else "audio"
        outputs = {shot.id: getattr(shot, attribute) for shot in shots}
    elif kind == "export":
        outputs = {out["path"]: True for out in project.exports if isinstance(out, dict) and out.get("path")}
    return _queue_fingerprint(kind, args, selection), outputs


def _reconcile_queue_task(row):
    kind = row["type"]
    args = row["request"]["args"]
    if kind not in {"images", "tts", "export"}:
        return None
    try:
        selection = _queue_project_and_shots(args)
        project, shots = selection
        if _queue_fingerprint(kind, args, selection) != row["signature"]:
            return None
        old_outputs = row["request"].get("outputs", {})
        if kind == "export":
            cover, expected = _studio_draft_inputs(project, _cover_state(project))
            for out in reversed(project.exports):
                path = out.get("path", "")
                if (path and path not in old_outputs and out.get("content_hash") == expected
                        and (Path(path) / "hu-buddy-manifest.json").is_file()
                        and _draft_media_matches(project, cover, out)):
                    return {"export_path": path}
            receipt = row["record"].get("draft_receipt")
            if (receipt and receipt.get("content_hash") == expected
                    and _draft_media_matches(project, cover, receipt)):
                path = Path(receipt["path"])
                root = Path((args.get("payload") or {}).get("draft_root") or
                            _configured_draft_root(store.setting("draft_root", ""))).resolve()
                manifest_path = path / "hu-buddy-manifest.json"
                if path.resolve().parent == root and (path / "draft_content.json").is_file() and manifest_path.is_file():
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    if manifest.get("project") == project.id:
                        _save_scoped_result(project.id, lambda current: current.exports.append(receipt))
                        return {"export_path": str(path)}
        else:
            attribute = "image" if kind == "images" else "audio"
            stale = bridge.stale_materials(project)
            if shots and all(_file_exists(getattr(shot, attribute))
                             and getattr(shot, attribute) != old_outputs.get(shot.id)
                             and attribute not in stale.get(shot.id, ()) for shot in shots):
                return {"generated": len(shots), "project": _project_payload(project)}
    except (OSError, HTTPException, ValueError):
        return None
    return None


def _resume_queue_provider(row):
    if row["type"] != "images":
        return ""
    ids = row["record"].get("provider_attempts", [])
    if len(ids) != 1:
        return ""
    args = row["request"]["args"]
    try:
        selection = _queue_project_and_shots(args)
        project, shots = selection
        if not (args.get("payload") or {}).keys() & {"shot_index", "shot_ref"} or len(shots) != 1:
            return ""
        if _queue_fingerprint("images", args, selection) != row["signature"]:
            return ""
        attempt = store.attempt_by_id(ids[0])
        if (not attempt or attempt["kind"] != "image" or attempt["scope"] != f"{project.id}/{shots[0].id}"
                or attempt["provider"] != get_image_profile(project)["id"]
                or attempt["status"] not in {"interrupted", "waiting_remote", "uncertain", "failed"}):
            return ""
        data = json.loads(attempt["data"])
        if not data.get("remote_terminal") and (attempt["remote_id"] or data.get("media_url")):
            return attempt["id"]
    except (KeyError, TypeError, OSError, ValueError, HTTPException):
        return ""
    return ""


@app.post("/api/tasks/{tid}/retry")
async def api_retry_task(tid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    record = tasks.get(tid)
    if record and record["status"] == "review_required":
        if payload.get("confirm_unknown") is not True:
            raise HTTPException(status_code=409, detail="请先核对服务商结果再确认重试")
        _acknowledge_queue_attempts(record)
    receipt = await queue_dispatch.retry(tid)
    if receipt is None:
        raise HTTPException(status_code=409, detail="此任务当前无法重试")
    return receipt


def _acknowledge_queue_attempts(record):
    attempts = [*record.get("provider_attempts", [])]
    if record.get("blocking_attempt"):
        attempts.append(record["blocking_attempt"])
    store.acknowledge_attempts(attempts, "studio_queue_user_confirmed_retry")


def _project_queue_inputs(project_id, mode, validate=False):
    if mode not in {"materials", "export"}:
        raise ValueError("请选择生成素材或生成并导出草稿")
    project = _load_project_or_404(project_id)
    require_valid_project(project)
    text = _copy_text_for_review(project)
    if not text or not store.copy_review(project_id, text):
        raise ValueError("请先确认当前口播稿")
    if not project.shots or any(not shot.text.strip() for shot in project.shots):
        raise ValueError("请先拆分分镜，并为每一镜填写旁白")
    _require_storyboard(project)
    stale = bridge.stale_materials(project)
    media = material_plan(project)
    images = [shot.id for index, shot in enumerate(project.shots)
              if index in media["images"] or "image" in stale.get(shot.id, ())]
    tts = [shot.id for index, shot in enumerate(project.shots)
           if index in media["audio"] or "audio" in stale.get(shot.id, ())]
    missing_prompts = [shot.id for shot in project.shots if shot.id in images and not shot.prompt.strip()]
    if validate:
        if images:
            config = get_image_profile(project)
            ratios, resolutions = image_options(config, RATIOS)
            if project.ratio not in ratios or project.resolution not in resolutions:
                raise ValueError("当前绘图模型不支持项目的画面比例或清晰度")
        if missing_prompts:
            _get_project_llm_profile(project, role="storyboard")
        if tts:
            get_tts_profile(project)
            if not project.voice_id.strip():
                raise ValueError("请先选择配音音色")
    settings = bridge.material_inputs(project)
    source = [text, project.category, project.storyboard_text_hash, project.subtitle_max_chars,
              [(shot.id, shot.text, shot.reference) for shot in project.shots], settings]
    export_path = ""
    if mode == "export":
        if validate:
            root = Path(_configured_draft_root(store.setting("draft_root", "")))
            if not root.is_absolute() or (root.exists() and not root.is_dir()):
                raise ValueError("请先选择有效的剪映草稿目录")
            if any(_draft_bgm_issues(project)):
                raise ValueError("请先检查自定义配乐和音量")
        cover = _cover_state(project)
        _, export_hash = _studio_draft_inputs(project, cover)
        if not images and not tts and media["subtitles"]:
            raise ValueError("部分分镜缺少可用字幕，请先补齐")
        existing = _existing_queue_draft(project, export_hash, _configured_draft_root(store.setting("draft_root", "")))
        if existing:
            export_path = existing["path"]
        export_inputs = copy.deepcopy(project)
        for shot in export_inputs.shots:
            shot.image = shot.audio = ""
            shot.duration_us = 0
            shot.subtitles = []
        source += [draft_content_hash(export_inputs), cover,
                   store.read_settings("draft_root", "studio_bgm_playlist:" + project_id,
                                       "studio_visual_assets:" + project_id, "studio_disclaimer_opacity:" + project_id)]
    total = len(project.shots)
    return {
        "title": project.title, "signature": digest(source), "stale": stale,
        "prompts": {shot.id: shot.prompt for shot in project.shots}, "missing_prompts": missing_prompts,
        "images": images, "tts": tts, "export_path": export_path,
        "progress": {"total": total, "images": total - len(images), "tts": total - len(tts),
                     "missing_prompts": len(missing_prompts)},
    }


def _existing_queue_draft(project, export_hash, draft_root=None):
    root = Path(draft_root).resolve() if draft_root else None
    for entry in reversed(project.exports):
        path = entry.get("path")
        if (path and entry.get("content_hash") == export_hash
                and (root is None or Path(path).resolve().parent == root)
                and (Path(path) / "draft_content.json").is_file()
                and (Path(path) / "hu-buddy-manifest.json").is_file()):
            return entry
    return None


def _draft_media_matches(project, cover, entry):
    expected = entry.get("source_media_hash")
    if not expected:
        return True  # Preserve historical drafts, which may have been edited in Jianying.
    playlist = _music_playlist(project) if project.bgm_mode == "custom" else []
    return expected == _draft_media_hash(_prepare_export_project(project), cover, playlist)


async def _submit_project_step(kind, project_id, payload):
    return await queue_dispatch.handlers[kind]({"pid": project_id, "payload": payload})


@app.post("/api/projects/{pid}/queue/preview")
async def api_project_queue_preview(pid: str, payload: dict[str, Any] = Body(...)):
    try:
        return _project_queue_inputs(pid, payload.get("mode"), validate=True)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@app.post("/api/projects/{pid}/queue")
async def api_project_queue_submit(pid: str, payload: dict[str, Any] = Body(...)):
    try:
        plan = project_queue.create(pid, payload.get("mode"), payload.get("regenerate_stale") is True,
                                    payload.get("signature"))
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return {"plan": plan}


@app.get("/api/project-queue")
async def api_project_queue_list():
    plans = tasks.queue.plans()
    for plan in plans:
        for job in plan["jobs"].values():
            record = tasks.get(job["id"]) or {}
            job.update(status=record.get("status", "interrupted"), message=record.get("message", ""))
        plan["requires_provider_review"] = any(job["status"] == "review_required" for job in plan["jobs"].values())
    return {"plans": plans}


@app.post("/api/project-queue/{plan_id}/{action}")
async def api_project_queue_control(plan_id: str, action: str, payload: dict[str, Any] = Body(default_factory=dict)):
    plan = tasks.queue.plan(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="找不到这个项目任务")
    previous_jobs = tuple(plan["jobs"].values())
    try:
        plan = project_queue.control(plan, action, confirm_unknown=payload.get("confirm_unknown") is True,
                                     regenerate_stale=payload.get("regenerate_stale") is True)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    if action == "resume" and payload.get("confirm_unknown") is True:
        for job in previous_jobs:
            if (record := tasks.get(job["id"])) and record["status"] == "review_required":
                _acknowledge_queue_attempts(record)
    return {"plan": plan}


@app.get("/api/tasks")
def api_list_tasks(active_project_id: str = "", include_project_titles: bool = False, summary: bool = False) -> dict[str, Any]:
    if active_project_id:
        return {"tasks": tasks.active_for_project(active_project_id),
                "archive_path": store.setting("studio_archive_path:" + active_project_id, "")}
    rows = tasks.list_all(limit=50, summary=summary)
    audio_projects = {}
    for row in rows:
        if not _is_alignment_preview(row):
            continue
        project_id = row["project_id"]
        if project_id not in audio_projects:
            try:
                project = store.load(project_id, track_changes=False)
            except ValueError:
                project = None
            audio_projects[project_id] = (project, _alignment_input(project)) if project else (None, None)
        project, current_input = audio_projects[project_id]
        task = tasks.get(row["id"]) if summary and project else row
        row["alignment_pending"] = bool(project and task and _pending_alignment_result(task, project, current_input))
        if not row["alignment_pending"]:
            row["message"] = "识别完成，当前无待确认方案"
    response = {"tasks": rows}
    if include_project_titles:
        response["project_titles"] = store.project_titles({row["project_id"] for row in rows if row.get("project_id")})
    return response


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


def _candidate_shot_media(project: Project, raw_project: dict, raw_before: Any):
    if not isinstance(raw_before, dict):
        return []
    try:
        candidate = decode_project_snapshot(raw_project, project.id)
        before = decode_project_snapshot(raw_before, project.id)
    except (OSError, ValueError, TypeError, KeyError):
        return []
    folder = store.project_dir(project).resolve()
    current = {shot.id: shot for shot in project.shots if shot.id not in project._projected_shot_ids}
    previous = {shot.id: shot for shot in before.shots if shot.id not in before._projected_shot_ids}
    items = []
    for shot in candidate.shots:
        if shot.id in candidate._projected_shot_ids:
            continue
        current_shot = current.get(shot.id)
        previous_shot = previous.get(shot.id)
        if not current_shot or (previous_shot is None and before._structure_warnings):
            continue
        for kind in ("image", "audio"):
            file = getattr(shot, kind)
            if not isinstance(file, str) or not file or file == getattr(current_shot, kind) or file == getattr(previous_shot, kind, None):
                continue
            if bridge.latest_material_entry(getattr(current_shot, f"{kind}_history"), file) is not None:
                continue
            path = _managed_file(file, "projects")
            if path and path.is_relative_to(folder):
                items.append((shot, kind, file))
    return items


def _candidate_cover(project: Project, data: dict):
    try:
        candidate = data["settings"]["studio_cover"]
        cover = _find_cover(_cover_history(candidate["history"]), candidate["active"])
        if not cover or _find_cover(_cover_state(project)["history"], cover["id"]):
            return None
        path = _managed_file(cover["path"], "projects")
        if path and path.is_relative_to(store.project_dir(project).resolve() / "cover"):
            return cover
    except (OSError, ValueError, TypeError, KeyError):
        return None
    return None


def _task_candidates(project: Project, task: dict | None):
    if not task or task.get("project_id") != project.id:
        return {}
    data = store.read_task_candidate(task["id"])
    raw_project = data.get("candidate")
    if not isinstance(raw_project, dict) or raw_project.get("id") != project.id:
        return {}
    candidates = {}
    if task.get("type") == "cover_generate" and (cover := _candidate_cover(project, data)):
        candidates["cover", "", cover["path"]] = cover
    for shot, kind, path in _candidate_shot_media(project, raw_project, data.get("before", {})):
        candidates[kind, shot.id, path] = shot
    return candidates


@app.get("/api/projects/{pid}/unadopted-media")
def api_unadopted_media(pid: str):
    project = _load_project_or_404(pid)
    entries = []
    candidates = (tasks.get(task_id) for task_id in store.candidate_task_ids())
    project_tasks = (task for task in candidates if task and task.get("project_id") == pid)
    for task in sorted(project_tasks, key=lambda item: item["created"], reverse=True):
        for (kind, shot_id, path), source in _task_candidates(project, task).items():
            text = source.get("config", {}).get("main_title", "封面") if kind == "cover" else source.text
            entries.append({"task_id": task["id"], "shot_id": shot_id, "kind": kind,
                            "path": path, "url": _media_url_for(path), "text": text})
    return {"items": entries}


def _apply_media_candidate(project, kind, path, source):
    if kind == "cover":
        if source is None:
            raise HTTPException(status_code=404, detail="找不到可采用的封面")
        state = _cover_state(project)
        state["history"].append(source)
        state["active"] = source["id"]
        project._pending_studio_settings = {"studio_cover": state}
        return

    if source is None:
        raise HTTPException(status_code=404, detail="找不到此镜头可采用的素材")
    target = next(shot for shot in project.shots if shot.id == source.id)
    fields = ("image", "image_hash", "style_snapshot") if kind == "image" else ("audio", "audio_hash", "duration_us", "subtitles")
    for field in fields:
        setattr(target, field, copy.deepcopy(getattr(source, field)))
    previous = getattr(target, f"{kind}_history")
    history = getattr(source, f"{kind}_history")
    if isinstance(history, list):
        for entry in history:
            if isinstance(entry, dict) and entry.get("path") == path and entry not in previous:
                previous.append(copy.deepcopy(entry))


@app.post("/api/projects/{pid}/unadopted-media")
def api_adopt_media(pid: str, payload: dict[str, Any] = Body(...)):
    project = _load_project_or_404(pid)
    if payload.get("updated") != project.updated:
        raise bridge.ProjectConflict()
    items = payload.get("items", [payload])
    if not isinstance(items, list) or not items or any(not isinstance(item, dict) for item in items):
        raise HTTPException(status_code=400, detail="请先选择待采纳素材")
    slots = set()
    candidates_by_task = {}
    for item in items:
        kind, shot_id = item.get("kind"), item.get("shot_id")
        if kind not in ("cover", "image", "audio") or (kind != "cover" and not isinstance(shot_id, str)):
            raise HTTPException(status_code=400, detail="素材类型或镜头无效")
        slot = (kind, "" if kind == "cover" else shot_id)
        if slot in slots:
            raise HTTPException(status_code=400, detail="同一镜头的同类素材只能采用一份")
        slots.add(slot)
        task_id = str(item.get("task_id") or "")
        if task_id not in candidates_by_task:
            candidates_by_task[task_id] = _task_candidates(project, tasks.get(task_id))
        path = item.get("path")
        source = candidates_by_task[task_id].get((*slot, path)) if isinstance(path, str) else None
        _apply_media_candidate(project, kind, path, source)
    store.save(project)
    return {"project": _project_payload(project), "adopted": len(items)}


@app.get("/api/records")
def api_get_records(days: int = Query(3, ge=1, le=30)) -> dict[str, Any]:
    from datetime import datetime, timedelta, timezone
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    parsed_rows = []
    for r in store.recent_attempts(cutoff, limit=100):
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
            if type(cost) not in (float, int) or not math.isfinite(cost):
                cost = None
        except OverflowError:
            cost = None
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
                "cost": cost,
                "currency": "USD" if cost is not None else "",
                "created": r["created"],
                "updated": r["updated"],
            }
        )
    cache_rows = (
        {**hit, "id": f"{task_id}-cache-{index}", "status": "succeeded",
         "cache_hit": True, "cost": 0, "currency": "", "scope": project_id}
        for task_id, project_id, index, hit in tasks.cache_hits_since(cutoff)
    )
    return {"records": nlargest(100, chain(parsed_rows, cache_rows), key=lambda row: row["created"])}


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
    return {"templates": _load_all_comment_templates(), "categories": COMMENT_GUIDE_CATEGORIES}


@app.post("/api/projects/{pid}/comment-guide/generate")
async def api_generate_comment_guide(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    mode = str(payload.get("mode") or "random").strip().lower()
    category = str(payload.get("category") or "").strip()
    count = max(1, min(8, int(payload.get("count") or 4)))
    brief = book_recreation.normalize_brief(store.setting("studio_book_recreation:" + pid, {}))
    info = project.intake_info if isinstance(project.intake_info, dict) else {}
    book_name = str(payload.get("book_name") or project.book_name or "").strip()
    title = str(payload.get("title") or project.title or "").strip()
    person_name = str(payload.get("person_name") or project.person_name or "").strip()
    author = str(payload.get("book_author") or project.book_author or brief.get("author") or "").strip()
    edition = str(brief.get("edition") or "").strip()
    episode_title = str(info.get("cover_main_title") or title or "").strip()

    if mode != "ai":
        exclude_ids = payload.get("exclude_ids") if isinstance(payload.get("exclude_ids"), list) else []
        picked = sample_comment_templates(
            _load_all_comment_templates(), category=category, count=count, exclude_ids=exclude_ids,
        )
        items = [
            {
                "id": tpl["id"],
                "name": tpl["name"],
                "category": tpl.get("category") or "showcase_no_cart",
                "text": _render_comment_guide_enhanced(
                    tpl["content"],
                    book_name=book_name,
                    title=title,
                    person_name=person_name,
                    author=author,
                    edition=edition,
                    episode_title=episode_title,
                ),
            }
            for tpl in picked
        ]
        return {"mode": "random", "category": category, "items": items}

    text = str(project.working_text or project.original_text or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="请先生成或填写文案内容，再使用 AI 定制评论包")
    cfg = _get_routine_llm_profile(project)
    api = API(store, cfg, bridge.CancelToken())
    cat_meta = next((c for c in COMMENT_GUIDE_CATEGORIES if c["key"] == category), None)
    cat_label = cat_meta["label"] if cat_meta else "通用带货与互动"
    sys_prompt = (
        "你是视频号图书带货评论区运营专家。严格遵守视频号合规规则，不编造未提供的价格、库存、疗效或福利抽奖。\n"
        "请根据提供的视频文案与书目资料，围绕指定场景生成一套可直接复制到评论区的引导文案：\n"
        "1. pinned_comment：置顶主评（1条，指路清晰，可含表情符号但自然克制；已挂商品指点商品卡；未挂车指点击我的头像 → 进入主页 → 点【商品橱窗】→ 找书名；若为看下集/置顶场景则写“下集已更新，点击我的头像进入主页...”）；\n"
        "2. followup_comment：置顶评论下的补充回复（1条，结合正文具体人物/章节/看点给出推荐理由，或提醒配封面实拍图对照）；\n"
        "3. faq_replies：3条最可能被读者问到的问题与简短回答（如问书名/问哪一版/问适不适合长辈或从哪章看）。\n"
        '仅返回 JSON 对象：{"pinned_comment":"","followup_comment":"","faq_replies":[{"q":"","a":""}]}。'
    )
    user_payload = {
        "scene": cat_label,
        "book_name": book_name,
        "author": author,
        "edition": edition,
        "person_name": person_name,
        "purchase_entry": brief.get("purchase_entry") or "",
        "selling_points": brief.get("selling_points") or "",
        "script_excerpt": text[:3500],
    }
    try:
        raw = await _limited(
            "text",
            api.llm,
            sys_prompt,
            json.dumps(user_payload, ensure_ascii=False),
            f"{pid}/comment-guide/ai",
        )
        parsed = book_recreation.parse_object(raw, getattr(api, "llm_finish_reason", None))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"AI 生成评论包失败：{exc}") from exc
    faq = [
        {"q": str(it.get("q") or "").strip()[:60], "a": str(it.get("a") or "").strip()[:240]}
        for it in (parsed.get("faq_replies") or [])[:4]
        if isinstance(it, dict) and str(it.get("a") or "").strip()
    ]
    return {
        "mode": "ai",
        "category": category,
        "pinned_comment": str(parsed.get("pinned_comment") or "").strip(),
        "followup_comment": str(parsed.get("followup_comment") or "").strip(),
        "faq_replies": faq,
    }


@app.post("/api/projects/{pid}/video-description/extract")
async def api_extract_video_description(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    script_text = str(payload.get("working_text") or project.working_text or project.original_text or "").strip()
    intake = project.intake_info if isinstance(project.intake_info, dict) else {}
    source_video = (
        (intake.get("source_video") or {})
        if copy_library.is_copy_document(project.id)
        else video_reference(intake)
    )
    if not isinstance(source_video, dict):
        source_video = {}
    source_desc = str(
        source_video.get("description")
        or intake.get("description")
        or intake.get("text")
        or ""
    ).strip()
    if not script_text and not source_desc:
        raise HTTPException(status_code=400, detail="请先填写口播文案或获取对标视频简介，再提取简介")

    cfg = _get_routine_llm_profile(project)
    api = API(store, cfg, bridge.CancelToken())
    sys_prompt = (
        "你是视频号图书短视频运营编辑。请根据提供的最新口播文案、书目信息与对标参考简介，"
        "提炼生成一条适合随视频发布的简介（video_description）：\n"
        "1. 1～3 句话，总字数控制在 120 字以内，概括核心人物/故事悬念或读书看点，吸引点击观看与互动；\n"
        "2. 以当前口播文案和书目信息为准，禁止照搬对标原简介，不编造未提供的事实、数据或商品低价承诺；\n"
        "3. 不要在简介中附带 #话题 标签（话题将单独使用对标标签）。\n"
        '仅返回 JSON 对象：{"video_description":"提取后的发布简介"}。'
    )
    user_payload = {
        "title": str(project.title or "").strip(),
        "book_name": str(project.book_name or "").strip(),
        "book_author": str(project.book_author or "").strip(),
        "person_name": str(project.person_name or "").strip(),
        "script_excerpt": script_text[:3500],
        "reference_description": source_desc[:800],
    }
    try:
        raw = await _limited(
            "text",
            api.llm,
            sys_prompt,
            json.dumps(user_payload, ensure_ascii=False),
            f"{pid}/video-description/extract",
        )
        parsed = book_recreation.parse_object(raw, getattr(api, "llm_finish_reason", None))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"提取简介失败：{exc}") from exc

    extracted_desc = str(parsed.get("video_description") or "").strip()[:200]
    if not extracted_desc:
        raise HTTPException(status_code=400, detail="未能提取出有效简介，请重试")

    source_tags = book_recreation.normalize_video_tags(source_video.get("tags") or [])
    project.video_description = extracted_desc
    if source_tags:
        project.video_tags = source_tags
    project.touch()
    store.save(project, preserve_conflict=False)
    return {
        "project": _project_payload(project),
        "video_description": project.video_description,
        "video_tags": project.video_tags,
        "used_source_tags": bool(source_tags),
    }


@app.post("/api/comment-guide/templates")
def api_create_comment_template(payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    fields = _comment_template_fields(payload)
    if not fields.get("name") or not fields.get("content"):
        raise HTTPException(status_code=400, detail="请填写模板名称和文案内容")
    new_tpl = {"id": str(payload.get("id") or "").strip() or uid(), **fields}
    with store.edit_comment_templates(_all_default_comment_templates()) as templates:
        visible = bridge.visible_comment_templates(templates)
        if any(t["id"] == new_tpl["id"] for t in visible):
            raise HTTPException(status_code=409, detail="模板 ID 已存在")
        templates.append(new_tpl)
    return {"template": new_tpl, "templates": [*visible, new_tpl]}


@app.put("/api/comment-guide/templates/{tid}")
def api_update_comment_template(tid: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    with store.edit_comment_templates(_all_default_comment_templates()) as templates:
        visible = bridge.visible_comment_templates(templates)
        target = next((t for t in visible if t["id"] == tid), None)
        if target is None:
            raise HTTPException(status_code=404, detail="评论区引导模板不存在")
        for field in ("name", "content", "category"):
            if field in payload and (value := str(payload[field]).strip()):
                target[field] = value
    return {"template": target, "templates": visible}


@app.delete("/api/comment-guide/templates/{tid}")
def api_delete_comment_template(tid: str) -> dict[str, Any]:
    with store.edit_comment_templates(ENHANCED_COMMENT_TEMPLATES) as templates:
        visible = bridge.visible_comment_templates(templates)
        targets = [t for t in visible if t["id"] == tid]
        if not targets:
            raise HTTPException(status_code=404, detail="评论区引导模板不存在")
        templates[:] = [t for t in templates if t not in targets]
    return {"ok": True, "templates": [t for t in visible if t["id"] != tid]}


# ── Project Copy / Shots / Audio / Cover / Export Aliases ────────────────────


@app.post("/api/projects/{pid}/copy/check")
async def api_project_copy_check(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_rewrite(pid, {**payload, "role": "review"})


@app.post("/api/projects/{pid}/copy/rewrite")
async def api_project_copy_rewrite(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_rewrite(pid, {**payload, "role": "rewrite"})


@app.post("/api/projects/{pid}/shots/first-image")
async def api_project_shots_first_image(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    return await api_project_images(pid, {**payload, "shot_index": 0})


def _sync_voice_script_for_shot_edit(p: Project, shot_idx: int, new_text: str) -> None:
    voice_script = str(getattr(p, "voice_script", "") or "").strip()
    if not voice_script:
        return
    sep = "\n\n"
    paras = [item.strip() for item in re.split(r"\r?\n\s*\r?\n", voice_script) if item.strip()]
    if len(paras) == 1 and "\n" in voice_script:
        lines = [ln.strip() for ln in voice_script.splitlines() if ln.strip()]
        if len(lines) == len(p.shots):
            paras = lines
            sep = "\n"
    if len(paras) == len(p.shots) and 0 <= shot_idx < len(paras):
        paras[shot_idx] = normalize_tts_text(str(new_text or "").strip())
        p.voice_script = sep.join(paras)
    else:
        p.voice_script = ""


@app.put("/api/projects/{pid}/shots/{shot_ref}")
def api_update_single_shot(pid: str, shot_ref: str, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    existing = p.shots[shot_idx]
    old_text = existing.text
    normalized = _normalize_shot_dict(payload, existing)
    for k, v in normalized.items():
        if k != "id":
            setattr(existing, k, v)
    if existing.text != old_text:
        _sync_voice_script_for_shot_edit(p, shot_idx, existing.text)
    if "subtitles" in normalized:
        try:
            validate_subtitles(existing)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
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
    return await api_project_images(pid, {**payload, "shot_ref": p.shots[shot_idx].id, "image_prompt": img_prompt})


@app.post("/api/projects/{pid}/shots/{shot_ref}/audio")
async def api_single_shot_audio(
    pid: str, shot_ref: str, payload: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    p = _load_project_or_404(pid)
    shot_idx = _resolve_shot_index(p, shot_ref)
    return await api_project_tts(pid, {**payload, "shot_ref": p.shots[shot_idx].id})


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


@app.post("/api/projects/{pid}/audio/align-upload")
async def api_project_audio_align_upload(
    pid: str,
    file: UploadFile = File(...),
    calibration_mode: str = Form(""),
    calibrate_mode: str = Form(""),
    cal_mode: str = Form(""),
    llm_model: str = Form(""),
    llm_profile_id: str = Form(""),
    asr_engine: str = Form(""),
    model: str = Form(""),
    language: str = Form("zh"),
    max_chars: int = Form(9),
    single_line: bool = Form(True),
    strip_punct: bool = Form(True),
    max_shots: int = Form(20),
) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    effective_cal = (calibration_mode or calibrate_mode or cal_mode or "local").strip()
    chosen_engine, chosen_model = _resolve_asr_choice(asr_engine, model, require_local_timestamps=True)
    if chosen_engine == "bailian" and not get_bailian_asr_config(store).get("api_key"):
        raise HTTPException(status_code=400, detail="请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")

    original_dir = store.project_dir(project) / "audio" / "imported" / "full"
    saved_path = await _archive_uploaded_file(file, original_dir)

    async def work(token, update):
        proj = store.load(pid)

        def step_cb(stage: int, pct: int, msg: str) -> None:
            phase = ("prepare_audio", "recognize", "audio_process", "calibrate")[min(stage, 3)]
            update(msg.replace("RTX 3060", "本地服务"), stage=stage, percent=min(90, pct), phase=phase)

        asr_result = await _transcribe_local_audio(
            pid + "/uploaded-audio-asr", saved_path,
            asr_engine=chosen_engine,
            asr_model=chosen_model,
            language=language or "zh",
            token=token,
            step_cb=step_cb,
            require_timestamps=True,
        )
        token.check()
        source_duration = await asyncio.to_thread(audio_duration, saved_path)
        if source_duration <= 0:
            raise ValueError("无法读取原始录音时长")
        # Resampling for recognition can round the end past the original file by a few samples.
        asr_result = {**asr_result, "duration_us": source_duration}
        protected_terms: list[str] = []
        for _f in ("person_name", "book_name"):
            _v = str(getattr(proj, _f, "") or "")
            protected_terms.extend(part for part in re.split(r"[、，,和与及《》\s]+", _v) if len(part) > 1)
        cues = build_ruled_cues(
            asr_result,
            max_chars=max(4, min(24, int(max_chars))),
            single_line=bool(single_line),
            strip_punct=bool(strip_punct),
            protected_terms=tuple(protected_terms),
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
            llm_cfg = _subtitle_llm_profile(llm_profile_id.strip(), llm_model.strip(), proj)
            cues, _ = await _limited(
                "text", calibrate_cues_llm,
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
        plan = _plan_recording_alignment(asr_result, cues, proj.shots, max_shots=max_shots or 20)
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
    return _task_submission(rec)


def _is_alignment_preview(task):
    return (task.get("type") == "audio_align_upload" and task.get("status") == "succeeded"
            and task.get("phase") == "confirm")


def _pending_alignment_result(task, project, current_input):
    if task.get("project_id") != project.id or not _is_alignment_preview(task):
        return None
    preview = task.get("result") or {}
    if (preview.get("alignments") and preview.get("alignment_input") == current_input
            and _alignment_source(project, preview.get("src_path") or "")):
        return preview
    return None


@app.get("/api/projects/{pid}/audio/pending-alignment")
def api_project_pending_alignment(pid: str, task_id: str = "") -> dict[str, Any]:
    project = _load_project_or_404(pid)
    current_input = _alignment_input(project)
    candidates = [tasks.get(task_id)] if task_id else tasks.list_all(
        project_id=pid, task_type="audio_align_upload")
    for task in candidates:
        if task and (preview := _pending_alignment_result(task, project, current_input)):
            return {"alignment": {
                "task_id": task["id"],
                "session_id": preview["src_path"],
                "alignments": preview["alignments"],
                "cues": preview.get("cues"),
                "text": preview.get("text"),
                "project_updated": preview["project_updated"],
            }}
    return {"alignment": None}


@app.post("/api/projects/{pid}/audio/apply-alignment")
async def api_project_audio_apply_alignment(
    pid: str, payload: dict[str, Any] = Body(...)
) -> dict[str, Any]:
    submitted_plan = payload.get("plan")
    raw_plan = _alignment_plan_rows(payload.get("alignments") if submitted_plan is None else submitted_plan)
    preview_input = None
    preview_rows = []
    if task_id := payload.get("preview_task_id"):
        task = tasks.get(str(task_id))
        preview = (task.get("result") or {}) if task and task.get("type") == "audio_align_upload" and task.get("project_id") == pid else {}
        if (not preview or preview.get("src_path") != (payload.get("src_path") or payload.get("session_id"))
                or preview.get("project_updated") != payload.get("project_updated") or len(preview["alignments"]) != len(raw_plan)):
            raise HTTPException(status_code=409, detail="对齐方案已失效，请重新识别")
        preview_input = preview.get("alignment_input")
        preview_rows = preview["alignments"]
        for row, original in zip(raw_plan, preview_rows):
            if row.get("index") != original["index"]:
                raise HTTPException(status_code=400, detail="对齐镜头顺序已变更，请重新识别")
            if original.get("needs_confirmation") and row.get("confirmed") is not True:
                raise HTTPException(status_code=400, detail=f"请先试听和确认第 {original['index'] + 1} 镜")
    norm_plan: list[dict[str, Any]] = []
    for i, row in enumerate(raw_plan):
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
        item["duration_us"] = end_us - start_us
        original_text = item.get("matched_text") or item.get("shot_text") or ""
        edited_text = str(item.get("subtitle_text") or "").strip()
        if edited_text and edited_text != original_text:
            item["cues"] = [{"start_us": 0, "end_us": item["duration_us"], "text": edited_text, "provenance": "manual"}]
        else:
            cue_origin = preview_rows[i]["start_us"] if preview_rows else old_start
            shift = cue_origin - start_us
            if shift:
                try:
                    item["cues"] = [
                        {**cue, "start_us": cue["start_us"] + shift, "end_us": cue["end_us"] + shift}
                        for cue in item.get("cues") or []
                    ]
                except (KeyError, TypeError) as exc:
                    raise HTTPException(status_code=400, detail=f"第 {i+1} 镜字幕时间无效") from exc
        if "index" not in item:
            item["index"] = i
        if isinstance(item.get("cues"), list):
            item["cues"] = _sanitize_shot_subtitles(item["cues"], item["duration_us"])
        norm_plan.append(item)
    mapped = {
        "project_id": pid,
        "src_path": str(payload.get("src_path") or payload.get("session_id") or payload.get("audio_path") or "").strip(),
        "full_text": str(payload.get("full_text") or "").strip(),
        "project_updated": payload.get("project_updated"),
    }
    return await _submit_alignment(mapped, norm_plan, preview_input)


def _target_shots_for_subtitles(proj: Project, payload: dict[str, Any]) -> list[Shot]:
    shot_ref = str(payload.get("shot_id") or payload.get("shot_ref") or "").strip()
    if shot_ref:
        idx = _resolve_shot_index(proj, shot_ref)
        return [proj.shots[idx]]
    return list(proj.shots)


@app.post("/api/projects/{pid}/subtitles/align")
async def api_project_subtitles_align(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    project = _load_project_or_404(pid)
    targets = _target_shots_for_subtitles(project, payload)
    with_audio = [shot for shot in targets if shot.audio]
    if not with_audio:
        raise HTTPException(status_code=400, detail="请先导入或生成配音")
    operation = targets[0].id if payload.get("shot_id") or payload.get("shot_ref") else "batch"
    chosen_engine, chosen_model = _resolve_asr_choice(
        str(payload.get("asr_engine") or ""),
        str(payload.get("asr_model") or payload.get("model") or ""),
        require_local_timestamps=True,
    )
    if chosen_engine == "bailian" and not get_bailian_asr_config(store).get("api_key"):
        raise HTTPException(status_code=400, detail="请先配置阿里云百炼 API Key（在「系统设置 → 路径与密钥」中填写）")
    numbers = {shot.id: index for index, shot in enumerate(project.shots, 1)}
    limit = max(4, min(24, project.subtitle_max_chars or 9))
    protected_terms = _project_protected_terms(project)

    def inputs(shot):
        return shot.audio, shot.audio_hash, shot.duration_us, shot.text, shot.subtitles

    async def work(token, update):
        errors = []
        results = {}
        total = len(with_audio)
        for index, shot in enumerate(with_audio):
            token.check()
            number = numbers[shot.id]
            update(f"正在校准第 {number} 镜字幕", phase="recognize", work=(index, total, "镜"))
            try:
                path = _managed_file(shot.audio, "projects")
                if not path:
                    raise ValueError("找不到配音文件")
                cues = shot.subtitles
                if not cues:
                    parts = split_caption_text(shot.text, limit, protected_terms=protected_terms)
                    if not parts:
                        raise ValueError("请先添加字幕或分镜旁白")
                    cues = [{"id": uid(), "text": part, "provenance": "aligned"} for part in parts]
                asr = await _transcribe_local_audio(
                    f"{pid}/{shot.id}/subtitle-asr", path,
                    asr_engine=chosen_engine,
                    asr_model=chosen_model,
                    token=token,
                    require_timestamps=True,
                )
                aligned = align_shot_subtitle_times(cues, asr, shot.duration_us)
                results[shot.id] = (shot, aligned)
            except httpx.RequestError:
                err_target = f"阿里云百炼 ({chosen_model})" if chosen_engine == "bailian" else "本地 Whisper"
                errors.append(f"第 {number} 镜：无法连接{err_target}")
            except (OSError, RuntimeError, ValueError) as exc:
                token.check()
                errors.append(f"第 {number} 镜：{exc}")

        token.check()
        update("正在保存校准结果", phase="write")
        updated = []
        conflicts = []

        def apply(latest):
            updated.clear()
            conflicts.clear()
            by_id = {shot.id: shot for shot in latest.shots}
            for shot_id, (original, aligned) in results.items():
                current = by_id.get(shot_id)
                if current is None or inputs(current) != inputs(original):
                    conflicts.append(f"第 {numbers[shot_id]} 镜：字幕、旁白或配音已变更，请重新校准")
                    continue
                current.subtitles = aligned
                validate_subtitles(current)
                updated.append(shot_id)
            if updated:
                latest.touch()

        if results:
            _save_scoped_result(pid, apply)
        errors.extend(conflicts)
        if operation != "batch" and errors:
            raise ValueError(errors[0])
        skipped = len(targets) - total
        summary = f"已校准 {len(updated)} 镜，跳过 {skipped} 镜，失败 {len(errors)} 镜"
        update(summary, phase="write", work=(total, total, "镜"))
        return {"updated_shots": len(updated), "skipped_shots": skipped, "errors": errors}

    rec = tasks.submit("shot_subtitle_align", work, project_id=pid, lane="audio",
                       operation=operation, phase="recognize", initial_message="正在准备校准字幕…")
    return _task_submission(rec)


@app.post("/api/projects/{pid}/subtitles/resegment")
def api_project_subtitles_resegment(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    try:
        limit = max(4, min(24, int(payload.get("max_chars") or proj.subtitle_max_chars or 9)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail="单行最大字数无效") from exc

    protected_terms = _project_protected_terms(proj)
    target_shots = _target_shots_for_subtitles(proj, payload)
    updated_shots = 0
    total_cues = 0
    for shot in target_shots:
        if not shot.subtitles and not (shot.duration_us > 0 and str(shot.text or "").strip()):
            continue
        new_cues = _resegment_shot_subtitles(shot, limit, protected_terms)
        shot.subtitles = new_cues
        validate_subtitles(shot)
        updated_shots += 1
        total_cues += len(new_cues)

    if updated_shots == 0:
        raise HTTPException(status_code=400, detail="当前没有可重排的字幕或配音")

    proj.touch()
    store.save(proj)
    return {
        "project": _project_payload(proj),
        "updated_shots": updated_shots,
        "total_cues": total_cues,
    }


@app.post("/api/projects/{pid}/subtitles/optimize")
async def api_project_subtitles_optimize(pid: str, payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    proj = _load_project_or_404(pid)
    mode = str(payload.get("mode") or "local").strip().lower()
    if mode not in ("local", "llm"):
        raise HTTPException(status_code=400, detail="优化模式仅支持 local 或 llm")
    try:
        limit = max(4, min(24, int(payload.get("max_chars") or proj.subtitle_max_chars or 9)))
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=400, detail="单行最大字数无效") from exc

    protected_terms = _project_protected_terms(proj)
    target_shots = _target_shots_for_subtitles(proj, payload)
    try:
        llm_cfg = _subtitle_llm_profile("", "", proj) if mode == "llm" else None
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    updated_shots = 0
    total_cues = 0
    changed_cues = 0
    fallback_ref = (proj.working_text or proj.original_text or "").strip()

    for shot in target_shots:
        cues = copy.deepcopy(shot.subtitles or [])
        if not cues:
            spoken = str(shot.text or "").strip()
            if spoken and int(getattr(shot, "duration_us", 0) or 0) > 0:
                cues = _split_timed_cues(spoken, 0, int(shot.duration_us), limit, "resegmented")
        if not cues:
            continue

        ref_text = str(shot.text or "").strip() or fallback_ref
        if ref_text:
            if mode == "local":
                cues, cal_changed = await asyncio.to_thread(
                    calibrate_cues_local,
                    cues,
                    ref_text,
                    strip_punct=True,
                )
                changed_cues += int(cal_changed or 0)
            else:
                try:
                    cues, cal_changed = await _limited(
                        "text",
                        calibrate_cues_llm,
                        store,
                        llm_cfg,
                        cues,
                        ref_text,
                        strip_punct=True,
                        token=bridge.CancelToken(),
                    )
                except (ValueError, RuntimeError) as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
                changed_cues += int(cal_changed or 0)

        shot.subtitles = cues
        new_cues = _resegment_shot_subtitles(shot, limit, protected_terms)
        shot.subtitles = new_cues
        validate_subtitles(shot)
        updated_shots += 1
        total_cues += len(new_cues)

    if updated_shots == 0:
        raise HTTPException(status_code=400, detail="当前没有可优化的字幕或配音")

    proj.touch()
    store.save(proj)
    return {
        "project": _project_payload(proj),
        "updated_shots": updated_shots,
        "total_cues": total_cues,
        "changed_cues": changed_cues,
        "mode": mode,
    }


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

    saved_path = await _archive_uploaded_file(file, store.root / "uploads") if file is not None else None

    expected_input = _alignment_input(initial)

    async def work(token, update):
        proj = _load_project_or_404(project_id)
        if _alignment_input(proj) != expected_input:
            raise HTTPException(status_code=409, detail="分镜或配音已变化，请重新匹配字幕")
        original = copy.deepcopy(proj.shots)
        original_text = _recording_text_snapshot(proj)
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
            plan = _plan_recording_alignment(asr_stub, norm_cues, proj.shots)
            await _cut_project_recording(proj, str(saved_path), plan, full_text, update)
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
            _merge_recording_result(latest, proj, original, original_text)

        saved = _save_scoped_result(project_id, apply)
        update("字幕已写入分镜", phase="write")
        return {"ok": True, "project": _project_payload(saved)}

    if background:
        rec = tasks.submit("subtitle_match", work, project_id=project_id, lane="audio",
                           phase="match", initial_message="正在准备字幕匹配…")
        return _task_submission(rec)
    return await work(bridge.CancelToken(), lambda *_args, **_kwargs: None)


_router_deps = SimpleNamespace(
    store=store,
    tasks=tasks,
    prompts=prompts,
    queue_dispatch=queue_dispatch,
    limited=_limited,
    managed_file=_managed_file,
    task_submission=_task_submission,
    copy_versions=_copy_versions,
    copy_document_or_404=_copy_document_or_404,
    production_project_or_404=_production_project_or_404,
    apply_project_updates=_apply_project_updates,
    project_payload=_project_payload,
    wenpp_state_for_project=_wenpp_state_for_project,
    copy_strict_wenpp_gate_enabled=_copy_strict_wenpp_gate_enabled,
    wenpp_passed=_wenpp_passed,
    natural_paragraph_mode=NATURAL_PARAGRAPH_MODE,
    api_whisper_transcribe=api_whisper_transcribe,
    api_whisper_calibrate=api_whisper_calibrate,
    split_timed_cues=_split_timed_cues,
)
app.include_router(create_events_router(tasks))
app.include_router(create_copy_library_router(_router_deps))
app.include_router(create_tools_router(_router_deps))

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
        index_html = _FRONTEND_DIST / "index.html"
        candidate = (_FRONTEND_DIST / full_path).resolve()
        if full_path and candidate != index_html and candidate.is_file() and _FRONTEND_DIST in candidate.parents:
            return FileResponse(path=str(candidate))
        if index_html.is_file():
            return FileResponse(path=str(index_html), headers={"Cache-Control": "no-store"})
        raise HTTPException(status_code=404, detail="Frontend index.html not found")
