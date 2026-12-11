"""HengHengMao v1 video extraction + Doubao V3 Standard ASR transcription client.

Automatically imports existing local HengHengMao and Doubao ASR keys from the
user's local skill secrets file into Windows Credential Manager (Secrets) on
first use, so no plaintext secrets ever appear in source code.
"""
from __future__ import annotations

import asyncio
import json
import re
import urllib.parse
import uuid
from pathlib import Path
import httpx
from .core import Secrets, uid, atomic_json

HENGHENGMAO_ENDPOINT = "https://api.meowload.net/openapi/v1/extract/post"
DOUBAO_ASR_SUBMIT = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/submit"
DOUBAO_ASR_QUERY = "https://openspeech.bytedance.com/api/v3/auc/bigmodel/query"
DEFAULT_DOUBAO_ASR_RESOURCE = "volc.seedasr.auc"

HENGHENGMAO_SECRET_REF = "intake-henghengmao-key"
DOUBAO_ASR_SECRET_REF = "intake-doubao-asr-key"

_LOCAL_SECRET_CANDIDATES = (
    Path.home() / ".codex" / "skills" / "wechat-book-commerce-v1" / "secrets" / "api-key.txt",
    Path(r"D:\0.搞钱\Agent\视频号图书带货\skill-v1.0\wechat-book-commerce-v1\secrets\api-key.txt"),
)


def _read_local_skill_keys():
    """Read HengHengMao & Doubao keys from local skill secrets file if present."""
    result = {}
    for path in _LOCAL_SECRET_CANDIDATES:
        try:
            if not path.is_file():
                continue
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                parts = re.split(r"[:：=]", line, maxsplit=1)
                if len(parts) != 2:
                    continue
                label, value = parts[0].strip().lower(), parts[1].strip()
                if not value:
                    continue
                if any(w in label for w in ("哼哼猫", "henghengmao")) and "henghengmao" not in result:
                    result["henghengmao"] = value
                elif any(w in label for w in ("豆包", "doubao", "volc")) and "doubao" not in result:
                    result["doubao"] = value
            if "henghengmao" in result and "doubao" in result:
                break
        except OSError:
            continue
    return result


def bootstrap_local_intake_keys():
    """Populate Windows Secrets from local skill key file if not yet stored."""
    hhm = Secrets.get(HENGHENGMAO_SECRET_REF) or ""
    db = Secrets.get(DOUBAO_ASR_SECRET_REF) or ""
    if hhm and db:
        return hhm, db
    local = _read_local_skill_keys()
    if not hhm and local.get("henghengmao"):
        try:
            Secrets.set(HENGHENGMAO_SECRET_REF, local["henghengmao"])
        except Exception:
            pass
        hhm = local["henghengmao"]
    if not db and local.get("doubao"):
        try:
            Secrets.set(DOUBAO_ASR_SECRET_REF, local["doubao"])
        except Exception:
            pass
        db = local["doubao"]
    return hhm, db


def get_intake_config(store):
    hhm_key, doubao_key = bootstrap_local_intake_keys()
    return {
        "hhm_endpoint": store.setting("intake_hhm_endpoint", HENGHENGMAO_ENDPOINT) or HENGHENGMAO_ENDPOINT,
        "hhm_key": hhm_key,
        "doubao_submit": store.setting("intake_doubao_submit", DOUBAO_ASR_SUBMIT) or DOUBAO_ASR_SUBMIT,
        "doubao_query": store.setting("intake_doubao_query", DOUBAO_ASR_QUERY) or DOUBAO_ASR_QUERY,
        "doubao_resource": store.setting("intake_doubao_resource", DEFAULT_DOUBAO_ASR_RESOURCE) or DEFAULT_DOUBAO_ASR_RESOURCE,
        "doubao_key": doubao_key,
    }


def save_intake_config(store, *, hhm_key=None, hhm_endpoint=None, doubao_key=None, doubao_resource=None, doubao_submit=None, doubao_query=None):
    if hhm_endpoint is not None and hhm_endpoint.strip():
        store.set_setting("intake_hhm_endpoint", hhm_endpoint.strip())
    if doubao_submit is not None and doubao_submit.strip():
        store.set_setting("intake_doubao_submit", doubao_submit.strip())
    if doubao_query is not None and doubao_query.strip():
        store.set_setting("intake_doubao_query", doubao_query.strip())
    if doubao_resource is not None and doubao_resource.strip():
        store.set_setting("intake_doubao_resource", doubao_resource.strip())
    if hhm_key:
        Secrets.set(HENGHENGMAO_SECRET_REF, hhm_key.strip())
    if doubao_key:
        Secrets.set(DOUBAO_ASR_SECRET_REF, doubao_key.strip())


async def extract_video_via_hhm(store, share_url: str, token, progress, project_dir: Path | None = None):
    cfg = get_intake_config(store)
    if not cfg["hhm_key"]:
        raise ValueError("请先配置哼哼猫 API Key（点击「采集/识别密钥」或在系统设置中填写）")
    url = (share_url or "").strip()
    if not url:
        raise ValueError("请先输入视频号链接")
    token.check()

    # Reuse cached extraction for the exact same URL within this project to avoid wasting credits
    cache_file = (project_dir / "source" / "hhm_extract.json") if project_dir else None
    result = None
    if cache_file and cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if cached.get("share_url") == url and isinstance(cached.get("result"), dict):
                result = cached["result"]
                progress("已复用本项目上次哼哼猫解析记录（不重复扣积分）…")
        except Exception:
            result = None

    if result is None:
        progress("正在调用哼哼猫 v1 接口解析视频信息…")
        headers = {
            "Authorization": "Bearer " + cfg["hhm_key"],
            "Accept-Language": "zh",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=20), follow_redirects=True) as client:
            resp = await client.post(cfg["hhm_endpoint"], json={"url": url}, headers=headers)
            if resp.status_code >= 400:
                reason = {
                    401: "哼哼猫 API Key 无效或未授权",
                    402: "哼哼猫积分不足",
                    403: "哼哼猫权限不足或被拒绝",
                    429: "哼哼猫请求频率超限，请稍后重试",
                }.get(resp.status_code, f"哼哼猫解析失败（HTTP {resp.status_code}）")
                raise ValueError(f"{reason}：{resp.text[:240]}")
            result = resp.json()
        if cache_file:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(cache_file, {"share_url": url, "result": result})

    medias = result.get("medias") or []
    video = next((m for m in medias if m.get("media_type") == "video"), None)
    if not video:
        raise ValueError("哼哼猫解析结果中未找到视频媒体，不能用图片或直播链接替代")
    variants = video.get("variants") or []
    variant = next((v for v in variants if v.get("is_default")), variants[0] if variants else {})
    media_headers = video.get("headers") or {}
    video_url = variant.get("video_url") or video.get("resource_url") or ""
    audio_url = variant.get("audio_url") or ""
    if not audio_url:
        audio_media = next((m for m in medias if m.get("media_type") == "audio"), None)
        if audio_media:
            audio_url = audio_media.get("resource_url") or ""

    # Prefer direct readable audio URL without custom headers; fallback to video_url
    asr_url = audio_url or video_url
    author = result.get("author") or {}
    raw_text = str(result.get("text") or "").strip()
    reference = video_reference(result)
    tags = reference["tags"]
    stats = result.get("stats") if isinstance(result.get("stats"), dict) else {}
    duration = video.get("duration") or result.get("duration") or variant.get("duration") or 0
    auto_cat_key, auto_cat_name = classify_video_category(
        str(result.get("title") or ""), raw_text, tags,
    )
    info = {
        "share_url": url,
        "id": str(result.get("id") or "").strip(),
        "title": str(result.get("title") or raw_text[:40] or "").strip(),
        "text": raw_text,
        "description": reference["description"],
        "tags": tags,
        "author": str(author.get("display_name") or author.get("username") or "").strip(),
        "site": str(result.get("site") or "").strip(),
        "created_at": str(result.get("created_at") or "").strip(),
        "duration": duration,
        "auto_category": auto_cat_key,
        "auto_category_name": auto_cat_name,
        "stats": stats,
        "video_url": video_url,
        "audio_url": audio_url,
        "asr_url": asr_url,
        "headers": media_headers,
        "cover_url": str(video.get("preview_url") or result.get("cover_url") or "").strip(),
        "raw": result,
    }
    if project_dir:
        info_file = project_dir / "source" / "video_info.json"
        info_file.parent.mkdir(parents=True, exist_ok=True)
        persisted = {k: v for k, v in info.items() if k not in ("raw", "headers")}
        atomic_json(info_file, persisted)
    return info


_CATEGORY_RULES = (
    ("health", "健康科普", ("养生", "脾胃", "失眠", "中医", "长寿", "血压", "血糖", "心脏", "肝", "肾", "关节", "膝盖", "体检", "抗衰", "气血", "饮食", "健康")),
    ("emotion_books", "情绪管理", ("情绪", "内耗", "焦虑", "抑郁", "心理", "自卑", "敏感", "原生家庭", "松弛感", "课题分离", "阿德勒", "自我疗愈")),
    ("person", "人物故事", ("传记", "一生", "传奇", "名人", "将军", "先生", "大师", "皇帝", "民国", "晚年", "人物", "救了", "英雄", "科学家")),
    ("culture", "国学文化", ("国学", "易经", "道德经", "论语", "庄子", "孔子", "禅", "佛", "古建筑", "博物馆", "历史", "朝代", "诗词", "传统文化", "山河")),
    ("folk", "民间故事", ("民间", "奇闻", "老辈", "山村", "老宅", "因果", "狐仙", "志怪", "古井", "传说")),
    ("commerce", "商品口播", ("好物", "必买", "神器", "测评", "开箱", "下单", "优惠", "性价比", "囤货", "小黄车", "推荐好书", "书单")),
    ("picturebook", "绘本故事", ("绘本", "童话", "亲子", "睡前故事", "小朋友", "儿童")),
    ("inspiration", "励志情感", ("成长", "自律", "清醒", "格局", "认知", "逆袭", "翻身", "婚姻", "人生", "赚钱", "富人", "思维")),
)


def video_reference(info: dict) -> dict:
    """Return public source metadata without media URLs, headers, or transcript data."""
    title = str(info.get("title") or "").strip()
    description = next((str(info.get(key) or "").strip() for key in ("description", "text", "title")
                        if str(info.get(key) or "").strip()), "")
    manual = info.get("tags")
    tags = []
    for item in manual if isinstance(manual, list) else []:
        value = item.get("name") or item.get("title") if isinstance(item, dict) else item
        if isinstance(value, str) and value.strip().strip("#"):
            tags.append(value.strip().strip("#"))
    tags.extend(re.findall(r"(?:#|＃)([^\s#＃，。,；;！？!?]{1,30})", "\n".join((title, description))))
    return {"title": title, "description": description, "tags": list(dict.fromkeys(tags))}


def classify_video_category(title: str = "", text: str = "", tags: list[str] | None = None) -> tuple[str, str]:
    blob = " ".join([str(title or ""), str(text or ""), " ".join(tags or [])]).lower()
    best_key, best_name, best_hits = "general", "通用口播", 0
    for key, name, keywords in _CATEGORY_RULES:
        hits = sum(1 for kw in keywords if kw in blob)
        if hits > best_hits:
            best_key, best_name, best_hits = key, name, hits
    return best_key, best_name


def load_saved_video_info(project_dir: Path | None):
    if not project_dir:
        return None
    info_file = project_dir / "source" / "video_info.json"
    if not info_file.is_file():
        return None
    try:
        data = json.loads(info_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def update_saved_video_info(project_dir: Path | None, updates: dict):
    if not project_dir:
        return
    info_file = project_dir / "source" / "video_info.json"
    info_file.parent.mkdir(parents=True, exist_ok=True)
    current = load_saved_video_info(project_dir) or {}
    current.update(updates)
    atomic_json(info_file, current)


async def transcribe_via_doubao_asr(store, media_url: str, token, progress, project_dir: Path | None = None, *, project_id=""):
    cfg = get_intake_config(store)
    if not cfg["doubao_key"]:
        raise ValueError("请先配置豆包语音识别 API Key（点击「采集/识别密钥」或在系统设置中填写）")
    url = (media_url or "").strip()
    if not url:
        raise ValueError("缺少可供豆包语音识别的音视频 URL")
    token.check()

    state_file = (project_dir / "source" / "doubao_asr_state.json") if project_dir else None
    request_id = ""
    attempt_id = ""
    resource = cfg["doubao_resource"]
    if state_file and state_file.is_file():
        try:
            saved = json.loads(state_file.read_text(encoding="utf-8"))
            if saved.get("media_url") == url and saved.get("request_id"):
                if saved.get("text"):
                    progress("已复用本项目上次豆包识别结果…")
                    return saved
                request_id = str(saved["request_id"])
                resource = str(saved.get("resource") or resource)
                attempt_id = str(saved.get("attempt_id") or "")
        except Exception:
            request_id = ""

    async with httpx.AsyncClient(timeout=httpx.Timeout(60, connect=20)) as client:
        if not request_id:
            request_id = str(uuid.uuid4())
            ext = Path(urllib.parse.urlsplit(url).path).suffix.lower().lstrip(".") or "mp3"
            payload = {
                "user": {"uid": "bingvbox-" + uid()[:8]},
                "audio": {"url": url, "format": ext},
                "request": {
                    "model_name": "bigmodel",
                    "enable_itn": True,
                    "enable_punc": True,
                    "enable_ddc": False,
                    "show_utterances": True,
                },
            }
            submit_headers = {
                "X-Api-Key": cfg["doubao_key"],
                "X-Api-Resource-Id": resource,
                "X-Api-Request-Id": request_id,
                "X-Api-Sequence": "-1",
                "Content-Type": "application/json",
            }
            progress("正在提交豆包 V3 语音识别任务…")
            if project_id:
                attempt_id = store.attempt("asr", project_id + "/intake-asr",
                                           {"model": resource, "request_id": request_id}, "doubao-asr")
            try:
                resp = await client.post(cfg["doubao_submit"], json=payload, headers=submit_headers)
            except (httpx.TimeoutException, httpx.NetworkError, asyncio.CancelledError):
                if attempt_id:
                    store.update_attempt(attempt_id, "uncertain", remote_id=request_id)
                    if state_file:
                        state_file.parent.mkdir(parents=True, exist_ok=True)
                        atomic_json(state_file, {"media_url": url, "request_id": request_id,
                                                 "resource": resource, "attempt_id": attempt_id})
                raise
            status = str(resp.headers.get("x-api-status-code", ""))
            log_id = str(resp.headers.get("x-tt-logid", ""))
            if resp.status_code >= 400 or (status and status != "20000000"):
                if attempt_id:
                    store.update_attempt(attempt_id, "uncertain" if resp.status_code >= 500 else "failed",
                                         remote_id=request_id)
                raise ValueError(f"豆包语音识别提交失败（HTTP {resp.status_code} / 状态 {status} / logid {log_id}）：{resp.text[:240]}")
            if attempt_id:
                store.update_attempt(attempt_id, "waiting_remote", remote_id=request_id)
            if state_file:
                state_file.parent.mkdir(parents=True, exist_ok=True)
                atomic_json(state_file, {"media_url": url, "request_id": request_id, "resource": resource,
                                         "log_id": log_id, "attempt_id": attempt_id})

        query_headers = {
            "X-Api-Key": cfg["doubao_key"],
            "X-Api-Resource-Id": resource,
            "X-Api-Request-Id": request_id,
            "Content-Type": "application/json",
        }
        for attempt in range(90):
            token.check()
            await asyncio.sleep(2)
            token.check()
            progress(f"豆包语音识别中…（第 {attempt + 1} 次查询）")
            qresp = await client.post(cfg["doubao_query"], json={}, headers=query_headers)
            code = str(qresp.headers.get("x-api-status-code", ""))
            log_id = str(qresp.headers.get("x-tt-logid", ""))
            if code in ("20000001", "20000002"):
                continue
            if code and code != "20000000":
                if attempt_id and qresp.status_code < 500:
                    store.update_attempt(attempt_id, "failed", remote_id=request_id)
                raise ValueError(f"豆包语音识别失败（状态码 {code} / logid {log_id}）：{qresp.text[:240]}")
            data = qresp.json()
            body = data.get("body", data) if isinstance(data, dict) else {}
            recognized = body.get("result", {}) if isinstance(body, dict) else {}
            text = str(recognized.get("text") or "").strip()
            if attempt_id and (code == "20000000" or text):
                audio_info = body.get("audio_info") if isinstance(body, dict) else None
                duration = audio_info.get("duration") if isinstance(audio_info, dict) else None
                usage = {"duration_us": duration * 1000} if type(duration) is int and duration >= 0 else {}
                store.update_attempt(attempt_id, "succeeded", remote_id=request_id, billing_usage=usage)
            if text:
                out = {
                    "media_url": url,
                    "request_id": request_id,
                    "resource": resource,
                    "log_id": log_id,
                    "text": text,
                    "utterances": recognized.get("utterances") or [],
                    "attempt_id": attempt_id,
                }
                if state_file:
                    atomic_json(state_file, out)
                return out
            raise ValueError("豆包语音识别完成，但返回文本为空")
        raise ValueError("豆包语音识别等待超时，下次可重试查询同一任务")
