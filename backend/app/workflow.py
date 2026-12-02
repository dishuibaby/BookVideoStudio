"""Guided creation: resume existing material, save every completed result."""
from __future__ import annotations

import asyncio
import copy
import json
import math
import shutil
from pathlib import Path

from .storyboard_state import storyboard_mode_current, require_current_storyboard
from .paragraph_storyboard import preserve_paragraph_budget
from .copy_rewrite import copy_is_locked
from .core import digest, now, parse_image_prompts, validate_subtitles
from .jobs import Cancelled
from .providers import (API, RATIOS, ContentReviewRejected, SafeConnectionFailure,
                        SpeechContentReviewRejected, Uncertain, image_request_signature, size_for)
from .prompt_results import IMAGE_OUTPUT_CONTRACT, LEGACY_IMAGE_OUTPUT_CONTRACT
from .image_quality import image_upscale_report, usable_picture
from .image_prompt_safety import neutralize_for_content_review
from .placeholders import apply_emergency_placeholder
from .speech_safety import neutralize_for_tts_review
from .storyboard_policy import long_shot_issues
from .stepfun_compat import (image_options, image_prompts_response_format, llm_input_variants,
                            structured_llm, tts_request_count)

PROMPT_BATCH_SIZE = 12
IMAGE_WORKERS = 3
IMAGE_SLOW_NOTICE_SECONDS = 90
UNATTENDED_RETRY_DELAY_SECONDS = 30
MAX_BORROWED_IMAGES = 5
MIN_BORROW_DISTANCE = 4
PREFERRED_BORROW_DISTANCE = 7
MAX_CONFIRMED_IMAGE_SUBMISSIONS = 3


def _confirmed_remote_image_failure(store, error):
    """Only a recorded terminal APIMart failure permits another paid POST."""

    if isinstance(error, (Uncertain, SafeConnectionFailure, ContentReviewRejected)):
        return False
    attempt_id = str(getattr(error, "attempt_id", "") or "")
    attempt = store.attempt_by_id(attempt_id) if attempt_id else None
    if not attempt or attempt.get("status") != "failed":
        return False
    try:
        data = json.loads(attempt.get("data") or "{}")
    except (TypeError, ValueError):
        return False
    return bool(
        data.get("remote_terminal") is True
        and data.get("remote_status") == "failed"
        and attempt.get("remote_id")
        and data.get("failure_kind") != "content_review"
    )


async def _image_with_confirmed_retries(api, store, token, progress, number, *args):
    """Retry only a confirmed failed remote task, never an unknown submit."""

    for submission in range(1, MAX_CONFIRMED_IMAGE_SUBMISSIONS + 1):
        try:
            return await api.image(*args)
        except Cancelled:
            raise
        except Exception as error:
            if (submission >= MAX_CONFIRMED_IMAGE_SUBMISSIONS
                    or not _confirmed_remote_image_failure(store, error)):
                raise
            progress(
                f"6/7 第 {number} 镜平台明确报告任务失败；"
                f"等待后进行第 {submission + 1}/{MAX_CONFIRMED_IMAGE_SUBMISSIONS} 次提交"
            )
            token.check()
            await asyncio.sleep(submission * 2)


async def llm_safety_rewrite(api, prompt, scope):
    """Ask the configured LLM for one conservative safety-only rewrite.

    The model is not allowed to invent a new scene.  A malformed or empty
    answer is treated as a failed recovery step and callers can fall back to
    the deterministic rewriter.
    """
    system = (
        "你是图片平台内容合规改写器。只改写下面的绘图提示词，使其更容易通过内容审核。"
        "必须保留主体、人数、场景、动作、时代、构图、镜头、色彩和画面数量；"
        "不得增加新人物、删掉关键情节、加入文字、品牌或艺术家名称。"
        "只返回改写后的绘图提示词正文，不要解释，不要 Markdown，不要 JSON。"
    )
    value = await api.llm(system, prompt, scope)
    if not isinstance(value, str):
        raise ValueError("LLM 合规改写没有返回文本")
    value = value.strip()
    if value.startswith("```") or not value or len(value) > 12000:
        raise ValueError("LLM 合规改写返回格式不合格")
    return value


async def llm_tts_safety_rewrite(api, narration, scope):
    """Rewrite only risky spoken wording after a TTS review rejection."""

    system = (
        "你是语音平台内容合规改写器。只调整可能触发语音审核的词句，使其表达更中性。"
        "必须保持原意、人物、时间、数字、事实、前后逻辑和行动引导不变；不得新增事实，"
        "不得删掉关键信息。只返回可以直接配音的完整旁白正文，不要解释、Markdown或JSON。"
    )
    value = await api.llm(system, narration, scope)
    if not isinstance(value, str):
        raise ValueError("语音合规改写没有返回文本")
    value = value.strip()
    if (not value or value.startswith("```") or value.startswith("{")
            or value.startswith("[") or len(value) > max(12000, len(narration) * 2)):
        raise ValueError("语音合规改写返回格式不合格")
    return value


async def _unattended_retry_pause(token, progress, label):
    """Give remote tasks time to settle before a read-only recovery pass."""

    seconds = max(0, int(UNATTENDED_RETRY_DELAY_SECONDS))
    if not seconds:
        return
    progress(f"{label}结果待确认，{seconds} 秒后只补查已知任务；不会盲目重提")
    for _ in range(seconds):
        token.check()
        await asyncio.sleep(1)


def _replace_shot_narration(project, shot, replacement):
    """Keep project copy, shot narration and later subtitles in sync."""

    original = shot.text
    replacement = str(replacement or "").strip()
    if not replacement or replacement == original:
        return False
    shot.text = replacement
    if project.working_text.count(original) == 1:
        revised = project.working_text.replace(original, replacement, 1)
        preserve_paragraph_budget(project, project.working_text, revised)
        project.working_text = revised
        project.storyboard_text_hash = digest(project.working_text)
    else:
        shot.source_range = []
    return True


def _reuse_distant_successful_images(project, store, indices, errors):
    """Use distant, genuine images for at most five failed shots.

    Adjacent pictures are never borrowed. A locally marked emergency frame is
    preferable to a near-duplicate when a short project has no distant donor.
    """

    pending = [int(index) for index in indices if not usable_picture(project.shots[index].image)]
    if not pending:
        return []
    already_borrowed = sum(
        bool(shot.image_history and shot.image_history[-1].get("source") in (
            "borrowed_nearest_successful_image", "borrowed_distant_successful_image",
            "automatic_fallback_placeholder"))
        for shot in project.shots
    )
    if len(pending) + already_borrowed > MAX_BORROWED_IMAGES:
        errors.append(f"本项目累计缺图 {len(pending) + already_borrowed} 张，超过最多 {MAX_BORROWED_IMAGES} 张的自动借图范围；已保留素材，等待人工处理")
        return []
    real = []
    for index, shot in enumerate(project.shots):
        if not usable_picture(shot.image):
            continue
        latest = shot.image_history[-1] if shot.image_history else {}
        if latest.get("source") not in (
            "automatic_fallback_placeholder", "black_placeholder",
            "borrowed_nearest_successful_image", "borrowed_distant_successful_image",
        ):
            real.append(index)
    filled = []
    donor_uses = {index: 0 for index in real}
    target = store.project_dir(project) / "images" / "borrowed"
    target.mkdir(parents=True, exist_ok=True)
    for index in pending:
        distant = [candidate for candidate in real
                   if abs(candidate - index) >= MIN_BORROW_DISTANCE]
        source_index = min(
            distant,
            key=lambda candidate: (
                donor_uses[candidate],
                abs(abs(candidate - index) - PREFERRED_BORROW_DISTANCE),
                -abs(candidate - index), candidate,
            ),
            default=None,
        )
        if source_index is None:
            apply_emergency_placeholder(
                project, store, index,
                reason="没有相隔至少四镜的真实图片；禁止使用相邻画面，改用明显标记的本机兜底图",
            )
            errors.append(f"第 {index + 1} 镜没有足够远的真实图片，已使用本机兜底图，避免相邻画面重复")
            filled.append(index)
            continue
        donor_uses[source_index] += 1
        source = project.shots[source_index]
        borrowed = target / f"{project.shots[index].id}-{source.id}.png"
        shutil.copy2(source.image, borrowed)
        record = {
            "path": str(borrowed), "source": "borrowed_distant_successful_image",
            "fallback_level": 5, "borrowed_from": source.id,
            "borrowed_from_shot": source_index + 1,
            "borrow_distance": abs(source_index - index), "created": now(),
        }
        shot = project.shots[index]
        shot.image = str(borrowed)
        shot.image_hash = digest(record)
        shot.image_history.append(record)
        shot.status = f"复用第 {source_index + 1} 镜图片（可稍后单独补图）"
        errors.append(f"第 {index + 1} 镜未生成，已自动复用第 {source_index + 1} 镜图片")
        filled.append(index)
    if filled:
        project.touch()
        store.save(project)
    return filled


class LongShotApprovalRequired(ValueError):
    """Raised before any paid image/TTS request when a long shot is unapproved."""

    def __init__(self, issues):
        self.issues = tuple(issues)
        numbers = "、".join(str(item.shot_index) for item in self.issues)
        super().__init__(f"第 {numbers} 镜超过 80 字或预计配音超过 20 秒，需要先明确确认")


def material_long_shot_issues(project, indices=None):
    """Return long-shot risks for the image/audio material selection."""

    if project.split_mode == "paragraph" and storyboard_mode_current(project):
        return []
    selected = None if indices is None else {int(index) + 1 for index in indices}
    issues = long_shot_issues(project.shots, project.speed)
    return [item for item in issues if selected is None or item.shot_index in selected]


def require_long_shot_approval(project, indices=None, *, approved=False):
    """Hard gate used by UI and non-UI material generation entry points."""

    issues = material_long_shot_issues(project, indices)
    if issues and not approved:
        raise LongShotApprovalRequired(issues)
    return issues


def image_resolution_metadata(path, project, shot=None):
    """Build JSON-safe image quality metadata for history and UI warnings."""

    shot = shot or None
    return image_upscale_report(
        path,
        project.width,
        project.height,
        crop=getattr(shot, "crop", (0, 0, 1, 1)),
        fit=getattr(shot, "fit", "cover"),
        scale=getattr(shot, "scale", 1.0),
    )


def exists(path):
    return bool(path) and Path(path).is_file()


def record_image_failure(shot, error, *, submission_signature="", submission_context=None):
    """Persist a UI-readable per-shot failure without inventing an image."""

    record = {
        "path": "",
        "source": "generation_failure",
        "status": "failed",
        "created": now(),
        "reason": str(error)[:700],
        "detail": str(getattr(error, "detail", ""))[:700],
        "failure_kind": getattr(error, "failure_kind", type(error).__name__),
        "submitted": getattr(error, "request_submitted", None),
        # Black-frame fallback is intentionally opt-in at the exception type.
        # A generic non-stop error may still mean an unresolved submission,
        # download failure or provider-wide fault and must never become
        # skippable merely because it lacks ``stop_batch``.
        "skippable": bool(getattr(error, "skippable_image", False)),
    }
    attempt_id=str(getattr(error,"attempt_id","") or "")
    if attempt_id:record["attempt_id"]=attempt_id
    if submission_signature:
        record["submission_signature"]=str(submission_signature)
    if submission_context:
        # Context contains only hashes/IDs and display settings, never an API
        # secret.  It explains which user-visible change will unlock a retry.
        record["submission_context"]=copy.deepcopy(submission_context)
    shot.image_history.append(record)
    return record


def image_submission_fingerprint(config, prompt, negative, project, shot, style=None):
    """Return the exact request signature plus a safe diagnostic context."""

    signature=image_request_signature(
        config,prompt,negative,project.ratio,project.resolution,shot.reference
    )
    context={
        "prompt_hash":digest(prompt),
        "negative_hash":digest(negative),
        "reference_hash":(
            digest(Path(shot.reference).read_bytes()) if shot.reference else ""
        ),
        "style_hash":digest(style or {}),
        "profile_id":str(config.get("id","") or ""),
        "model":str(config.get("model","") or ""),
        "ratio":project.ratio,
        "resolution":project.resolution,
    }
    return signature,context


def first_submitted_review_retry(project, store, prompts, image_config):
    """Describe whether the first real review failure still has identical input.

    Circuit-breaker skips are deliberately ignored: those shots were never
    submitted and therefore do not require individual edits before recovery.
    The attempt database is also checked so projects created by older releases,
    whose image history lacks ``submission_signature``, remain protected.
    """

    style=project_style(project,prompts,store)
    for index in material_plan(project)["images"]:
        shot=project.shots[index]
        submitted=[item for item in shot.image_history
                   if item.get("source")=="generation_failure"
                   and item.get("failure_kind")=="content_review"
                   and item.get("submitted") is True]
        if not submitted:
            continue
        composed=prompts.compose(shot.prompt,style)
        negative=style.get("negativePrompt","")
        signature,_context=image_submission_fingerprint(
            image_config,composed,negative,project,shot,style
        )
        unchanged=any(
            item.get("submission_signature")==signature for item in submitted
        )
        if not unchanged:
            scope=project.id+"/"+shot.id
            for attempt in store.matching_attempts("image",scope,signature):
                try:data=json.loads(attempt.get("data") or "{}")
                except (TypeError,ValueError):continue
                if (attempt.get("status")=="failed"
                        and data.get("failure_kind")=="content_review"
                        and data.get("submitted") is True):
                    unchanged=True
                    break
        return {"shot_index":index+1,"unchanged":unchanged,"signature":signature}
    return None


def record_image_not_submitted(shot, reason):
    """Persist a circuit-breaker skip without pretending the provider failed.

    This is deliberately a different history source from ``generation_failure``.
    It cannot count towards the two submitted review failures required for a
    black placeholder, and a later resume starts from this missing shot.
    """

    record = {
        "path": "",
        "source": "generation_skipped",
        "status": "not_submitted",
        "created": now(),
        "reason": str(reason)[:700],
        "detail": "后续请求在本机熔断，未发送到图片平台",
        "failure_kind": "circuit_breaker",
        "submitted": False,
        "skippable": False,
    }
    shot.image_history.append(record)
    return record


def circuit_breaker_unsubmitted_indices(project):
    """Return zero-based missing shots whose latest image event was a breaker skip."""

    result = []
    for index, shot in enumerate(project.shots):
        if usable_picture(shot.image) or not shot.image_history:
            continue
        latest = shot.image_history[-1]
        if (latest.get("source") == "generation_skipped"
                and latest.get("failure_kind") == "circuit_breaker"
                and latest.get("submitted") is False):
            result.append(index)
    return result


def review_hash(project):
    return digest([(s.id, s.text, s.prompt, s.reference) for s in project.shots])


def material_plan(project):
    images = [i for i, s in enumerate(project.shots) if not usable_picture(s.image)]
    audio = [i for i, s in enumerate(project.shots) if not exists(s.audio)]
    prompts = [i for i in images if not project.shots[i].prompt.strip()]
    subtitles = []
    for i, s in enumerate(project.shots):
        if not exists(s.audio):
            continue
        try:
            if not s.subtitles:
                raise ValueError("missing")
            validate_subtitles(s)
        except (ValueError, KeyError, TypeError):
            subtitles.append(i)
    return {"images": images, "audio": audio, "prompts": prompts, "subtitles": subtitles}


def request_count(project, plan, profiles=None):
    tts_config = (profiles or {}).get("tts")
    return (math.ceil(len(plan["prompts"]) / PROMPT_BATCH_SIZE) + len(plan["images"])
            + sum(tts_request_count(project.shots[i].text, tts_config) for i in plan["audio"]))


def required_profiles(plan):
    return (["llm"] if plan["prompts"] else []) + (["image"] if plan["images"] else []) + (["tts"] if plan["audio"] else [])


def project_style(project,prompts,store):
    for shot in project.shots:
        if shot.style_snapshot.get('id')==project.style_id:
            return copy.deepcopy(shot.style_snapshot)
    return prompts.style(project.style_id,store.setting('custom_styles',[]))


def cached_image_prompts(store, config, system, payload, scope, shots):
    """Read-only lookup; reuse only exact request inputs and validated full results."""
    response_format = image_prompts_response_format(config, len(shots))
    for template in (system + IMAGE_OUTPUT_CONTRACT, system + LEGACY_IMAGE_OUTPUT_CONTRACT, system):
        for inputs in llm_input_variants(config, digest(template), payload, response_format):
            for attempt in store.matching_attempts("llm", scope, digest(inputs)):
                if attempt["status"] != "succeeded":
                    continue
                raw = json.loads(attempt["data"]).get("raw_output")
                if not raw:
                    continue
                try:
                    values = parse_image_prompts(raw, shots)
                except ValueError:
                    continue
                return values, attempt["id"]
    return None


def validate_material_inputs(project, profiles, plan):
    require_current_storyboard(project)
    for i, shot in enumerate(project.shots):
        if not shot.text.strip():
            raise ValueError(f"第 {i + 1} 镜还没有旁白，请先填写或删除空镜头")
        if i in plan["audio"] and len(shot.text) > 10000:
            raise ValueError(f"第 {i + 1} 镜超过 10000 字，请先拆分镜头")
    if plan["audio"] and not project.voice_id.strip():
        raise ValueError("请选择配音音色，再开始生成")
    if plan["images"]:
        cfg = profiles["image"]
        ratios, resolutions = image_options(cfg, RATIOS)
        if project.ratio not in ratios:
            raise ValueError("当前绘图配置不支持该画面比例，请在项目设置中重新选择")
        if project.resolution not in resolutions:
            raise ValueError("当前绘图配置不支持该清晰度档位，请在项目设置中重新选择")
        size_for(cfg, project.ratio, project.resolution)
        for i in plan["images"]:
            reference = project.shots[i].reference
            if reference and not exists(reference):
                raise ValueError(f"第 {i + 1} 镜的参考图文件已丢失，请重新选择")
            if reference and cfg["provider"] == "modelscope" and "edit" not in cfg["model"].lower():
                raise ValueError("当前绘图模型不支持参考图，请切换支持参考图的配置")


async def generate_materials(project, store, prompts, profiles, token, progress, api_factory=None,
                             *, allow_long_shots=False):
    """One user-approved job; no callback chaining or automatic paid retry."""
    api_factory = api_factory or API
    plan = material_plan(project)
    validate_material_inputs(project, profiles, plan)
    material_indices = sorted(set(plan["images"] + plan["audio"]))
    require_long_shot_approval(project, material_indices, approved=allow_long_shots)
    apis = {kind: api_factory(store, profiles[kind], token, progress) for kind in required_profiles(plan)}
    # TTS moderation recovery may need the text model even when all image
    # prompts were already prepared and the normal material plan lists only
    # image/TTS providers.  Constructing the adapter itself is free.
    if plan["audio"] and "llm" in profiles and "llm" not in apis:
        apis["llm"] = api_factory(store, profiles["llm"], token, progress)
    style = project_style(project,prompts,store) if plan['images'] else {}
    errors = []

    for offset in range(0, len(plan["prompts"]), PROMPT_BATCH_SIZE):
        token.check()
        indices = plan["prompts"][offset:offset + PROMPT_BATCH_SIZE]
        shots = [project.shots[i] for i in indices]
        first_shot=indices[0]+1;last_shot=indices[-1]+1
        progress(f"3/7 分镜拆分 · 正在预生成并校验画面提示词 · 第 {first_shot}～{last_shot} 镜 · "
                 f"本轮 {min(offset + len(indices), len(plan['prompts']))}/{len(plan['prompts'])}")
        payload = json.dumps([{"id": n, "cap": s.text} for n, s in enumerate(shots, 1)], ensure_ascii=False)
        system = prompts.role(project.category, "image")
        cached = cached_image_prompts(store, profiles["llm"], system, payload, project.id, shots)
        if cached:
            values, attempt_id = cached
            progress(f"3/7 分镜拆分 · 已恢复并校验画面提示词 · {len(values)} 镜（本批未重新调用模型）")
        else:
            response_format = image_prompts_response_format(profiles["llm"], len(shots))
            raw = await structured_llm(apis["llm"], profiles["llm"], system + IMAGE_OUTPUT_CONTRACT,
                                       payload, project.id, response_format)
            values = parse_image_prompts(raw, shots)
        for shot, value in zip(shots, values):
            shot.prompt = value
        project.generation_review_hash = review_hash(project)
        project.touch()
        store.save(project)

    # Prompts are validated before the first paid material request.  A single
    # narration failure must not prevent later narration or the image pass.
    uncertain_audio = []
    for position, i in enumerate(plan["audio"], 1):
        token.check()
        shot = project.shots[i]
        progress(f"4/7 正在生成配音 · 第 {i + 1}/{len(project.shots)} 镜（本批 {position}/{len(plan['audio'])}）")
        try:
            scope = project.id + "/" + shot.id
            info = await apis["tts"].synthesize(
                shot.text, project.voice_id, project.speed,
                store.project_dir(project) / "audio", scope,
            )
            shot.audio = info["path"]
            shot.duration_us = info["duration_us"]
            shot.subtitles = info["subtitles"]
            shot.audio_hash = info["input_hash"]
            shot.audio_history.append(info)
            shot.status = "配音已完成"
            actionable = [warning for warning in info["warnings"]
                          if warning != "本段没有可信字幕时间戳"]
            if actionable:
                errors.append(f"第 {i + 1} 镜配音已保留，字幕需校对：" + ";".join(actionable))
            project.touch()
            store.save(project)
        except Cancelled:
            raise
        except SpeechContentReviewRejected as first_error:
            if copy_is_locked(project):
                shot.status = "配音审核未通过，已保留确认文案，等待人工处理"
                store.save(project)
                errors.append(f"第 {i + 1} 镜：{first_error}；已保留确认文案，未自动改写或重提配音")
                continue
            original_text = shot.text
            safer_text = ""
            try:
                if apis.get("llm") is not None:
                    progress(f"4/7 第 {i + 1} 镜配音内容被拒绝，正在保守改写措辞")
                    safer_text = await llm_tts_safety_rewrite(
                        apis["llm"], original_text,
                        f"{project.id}/{shot.id}/tts-safety-rewrite",
                    )
            except Cancelled:
                raise
            except Exception:
                safer_text = ""
            if not safer_text or safer_text == original_text:
                safer_text = neutralize_for_tts_review(original_text, strict=True)
            if safer_text == original_text:
                shot.status = "配音内容审核未通过，需人工修改"
                store.save(project)
                errors.append(f"第 {i + 1} 镜：{first_error}；保守改写未产生新文案，未重复提交")
                continue
            try:
                # One changed, bounded retry only. Do not loop around an
                # explicit provider rejection or silently change the script
                # before a successful audio result exists.
                info = await apis["tts"].synthesize(
                    safer_text, project.voice_id, project.speed,
                    store.project_dir(project) / "audio", scope, force=True,
                    chunk_limit=40,
                )
                _replace_shot_narration(project, shot, safer_text)
                shot.audio = info["path"]
                shot.duration_us = info["duration_us"]
                shot.subtitles = info["subtitles"]
                shot.audio_hash = info["input_hash"]
                shot.audio_history.append({**info, "source": "tts_review_neutralized",
                                           "original_text_hash": digest(original_text)})
                shot.status = "配音已完成（审核后保守改写）"
                project.touch()
                store.save(project)
                continue
            except Cancelled:
                raise
            except Exception as retry_error:
                shot.status = "配音改写重试失败，需人工处理"
                store.save(project)
                errors.append(f"第 {i + 1} 镜：{retry_error}（首次：{first_error}）")
        except Exception as e:
            shot.status = "配音失败"
            store.save(project)
            errors.append(f"第 {i + 1} 镜：{e}")
            if isinstance(e, (Uncertain, SafeConnectionFailure)):
                uncertain_audio.append((i, isinstance(e, SafeConnectionFailure),
                                        str(getattr(e,"attempt_id","") or "")))
            elif getattr(e, "status", None) in (401, 402, 403):
                errors.append("配音服务账号或余额异常，已停止继续调用该服务")
                break

    # Never force a second paid request after an uncertain POST.  synthesize()
    # can reuse a saved URL, or safely retry an explicitly pre-submit failure;
    # an unknown StepFun outcome remains blocked by check_uncertain().
    safe_audio = [(i, safe, aid) for i, safe, aid in uncertain_audio
                  if safe or (aid and (row := store.attempt_by_id(aid))
                              and json.loads(row["data"]).get("media_url"))]
    if safe_audio and project.auto_black_placeholder:
        await _unattended_retry_pause(token, progress, "配音")
    for i, _, _ in safe_audio if project.auto_black_placeholder else ():
        token.check()
        shot = project.shots[i]
        if exists(shot.audio):
            continue
        scope = project.id + "/" + shot.id
        try:
            progress(f"4/7 正在安全复核第 {i + 1} 镜配音（不强制重提）")
            info = await apis["tts"].synthesize(
                shot.text, project.voice_id, project.speed,
                store.project_dir(project) / "audio", scope,
            )
            shot.audio = info["path"]
            shot.duration_us = info["duration_us"]
            shot.subtitles = info["subtitles"]
            shot.audio_hash = info["input_hash"]
            shot.audio_history.append({**info, "source": "unattended_safe_recovery"})
            shot.status = "配音已完成（安全恢复）"
            project.touch()
            store.save(project)
            errors.append(f"第 {i + 1} 镜配音安全恢复成功")
        except Cancelled:
            raise
        except Exception as e:
            shot.status = "配音结果待核对" if isinstance(e, Uncertain) or getattr(e,"failure_kind","")=="unresolved_uncertain" else "配音安全恢复失败"
            store.save(project)
            errors.append(f"第 {i + 1} 镜配音未自动重提：{e}")

    if plan["prompts"]:
        progress(f"5/7 画面提示词已完成并保存 · 共 {len(plan['prompts'])} 镜")

    async def generate_one_image(i, position):
            token.check()
            shot = project.shots[i]
            progress(f"6/7 生图 Worker 正在处理第 {i + 1}/{len(project.shots)} 镜（本批 {position}/{len(plan['images'])}）")
            composed_prompt=prompts.compose(shot.prompt,style)
            negative_prompt=style.get("negativePrompt","")
            submission_signature,submission_context=image_submission_fingerprint(
                profiles["image"],composed_prompt,negative_prompt,project,shot,style
            )
            try:
                scope = project.id + "/" + shot.id
                remote = asyncio.create_task(_image_with_confirmed_retries(
                    apis["image"], store, token, progress, i + 1,
                    composed_prompt, negative_prompt, project.ratio, project.resolution,
                    store.project_dir(project) / "images" / "original", scope, shot.reference,
                ))
                done, _ = await asyncio.wait({remote}, timeout=IMAGE_SLOW_NOTICE_SECONDS)
                hung = not done
                if hung:
                    shot.status = "生图排队较久，后台等待中"
                    store.save(project)
                    progress(f"6/7 第 {i + 1} 镜排队较久已挂起；其他 Worker 继续处理")
                info = await remote
                info.update(style_snapshot=copy.deepcopy(style), prompt=shot.prompt,
                            ratio=project.ratio, resolution=project.resolution)
                shot.image = info["path"]
                info["image_quality"] = image_resolution_metadata(shot.image, project, shot)
                shot.image_hash = info["input_hash"]
                shot.style_snapshot = copy.deepcopy(style)
                shot.image_history.append(info)
                shot.status = "挂起后原任务自然完成" if hung else "图片已完成"
                project.touch()
                store.save(project)
                token.check()
                return "ok"
            except Cancelled:
                raise
            except Exception as e:
                failure_recorded = False
                if isinstance(e, ContentReviewRejected):
                    record_image_failure(
                        shot,e,submission_signature=submission_signature,
                        submission_context=submission_context,
                    )
                    failure_recorded = True
                    shot.status = "图片审核失败，正在降敏重试"
                    store.save(project)
                    safe_prompt = None
                    try:
                        progress(f"6/7 第 {i + 1} 镜 · LLM 正在进行一次合规提示词改写")
                        safe_prompt = await llm_safety_rewrite(
                            apis["llm"], shot.prompt,
                            f"{project.id}/{shot.id}/image-safety-rewrite",
                        )
                    except Exception as rewrite_error:
                        progress(f"6/7 第 {i + 1} 镜 · LLM 改写不可用，改用本地降敏规则")
                    if not safe_prompt:
                        safe_prompt = neutralize_for_content_review(shot.prompt)
                    safe_signature,safe_context=image_submission_fingerprint(
                        profiles["image"],safe_prompt,"",project,shot,
                        {"id":"content_review_l1"},
                    )
                    progress(f"6/7 第 {i + 1} 镜未通过内容审核 · 正在使用 L1 降级提示词重试 1 次")
                    try:
                        info = await apis["image"].image(
                            safe_prompt, "", project.ratio, project.resolution,
                            store.project_dir(project) / "images" / "original", scope,
                            shot.reference,
                        )
                        shot.prompt = safe_prompt
                        info.update(
                        style_snapshot={"id": "content_review_l2_llm", "name": "L2 LLM 合规降级"},
                            prompt=safe_prompt, ratio=project.ratio, resolution=project.resolution,
                        )
                        shot.image = info["path"]
                        info["image_quality"] = image_resolution_metadata(shot.image, project, shot)
                        shot.image_hash = info["input_hash"]
                        shot.style_snapshot = copy.deepcopy(info["style_snapshot"])
                        shot.image_history.append(info)
                        shot.status = "LLM 合规改写重试成功"
                        project.touch()
                        store.save(project)
                        errors.append(f"第 {i + 1} 镜首次审核失败，L1 降级重试成功")
                        return "ok"
                    except Cancelled:
                        raise
                    except Exception as retry_error:
                        if isinstance(retry_error, ContentReviewRejected):
                            record_image_failure(
                                shot, retry_error,
                                submission_signature=safe_signature,
                                submission_context=safe_context,
                            )
                        e = retry_error

                shot.status = "生图失败"
                if not failure_recorded or not isinstance(e, ContentReviewRejected):
                    current_signature=(safe_signature if failure_recorded else submission_signature)
                    current_context=(safe_context if failure_recorded else submission_context)
                    record_image_failure(shot,e,submission_signature=current_signature,
                                         submission_context=current_context)
                store.save(project)
                errors.append(f"第 {i + 1} 镜：{e}")
                if isinstance(e, SafeConnectionFailure): return "connection_unavailable"
                if isinstance(e, Uncertain): return "uncertain"
                attempt_id=str(getattr(e,"attempt_id","") or "")
                attempt=store.attempt_by_id(attempt_id) if attempt_id else None
                if (attempt and attempt["remote_id"]
                        and not json.loads(attempt["data"]).get("remote_terminal")):
                    return "recoverable"
                # These responses describe a shared account/channel problem,
                # not a defect in this shot. In particular, fanning out after
                # a 429 turns one rate-limit response into dozens of failures.
                if getattr(e, "status", None) in (401, 402, 403, 429):
                    return "global_stop"
                return "failed"

    # Submit bounded groups. An uncertain result never causes a blind POST.
    image_indices = plan["images"]
    offset = 0
    first_group = True
    uncertain_images = []
    global_image_stop = False
    while offset < len(image_indices):
        # Keep a single canary before normal bounded fan-out so a global account
        # problem is visible without creating a large burst of failed calls.
        capacity = 1 if first_group else IMAGE_WORKERS
        first_group = False
        batch = image_indices[offset:offset + capacity]
        results = await asyncio.gather(*(
            generate_one_image(index, offset + position + 1)
            for position, index in enumerate(batch)
        ))
        offset += len(batch)
        if "global_stop" in results:
            progress(
                "图片服务账号、额度或限流异常；已停止向该通道提交后续镜头。"
                "已完成素材保留，恢复服务后只补缺图"
            )
            global_image_stop = True
            break
        if results and all(result == "connection_unavailable" for result in results):
            # The canary (or an entire worker group) could not establish a
            # connection. Probe just one missing image after a short wait;
            # fanning out across every remaining shot would repeat the same
            # safe but slow failure on both primary and backup endpoints.
            await _unattended_retry_pause(token, progress, "生图服务连接")
            progress("生图服务连接仍需确认，只安全复试一个镜头")
            probe = await generate_one_image(batch[0], offset)
            results[0] = probe
            if probe == "connection_unavailable":
                errors.append("生图服务连续两轮无法建立连接，已停止本批后续生图提交；已完成素材保留，网络恢复后只补缺图")
                global_image_stop = True
                break
        uncertain_images.extend(
            index for index, result in zip(batch, results)
            if result in ("uncertain", "recoverable", "connection_unavailable")
        )

    safe_images=[]
    for index in uncertain_images:
        latest=project.shots[index].image_history[-1] if project.shots[index].image_history else {}
        if latest.get("failure_kind")=="SafeConnectionFailure":
            safe_images.append(index)
            continue
        aid=latest.get("attempt_id")
        attempt=store.attempt_by_id(aid) if aid else None
        if (attempt and (attempt["remote_id"] or json.loads(attempt["data"]).get("media_url"))
                and not json.loads(attempt["data"]).get("remote_terminal")):
            safe_images.append(index)
    if safe_images and project.auto_black_placeholder:
        await _unattended_retry_pause(token, progress, "图片")
    for position, index in enumerate(
        safe_images if project.auto_black_placeholder else (), 1
    ):
        if usable_picture(project.shots[index].image):
            continue
        progress(f"6/7 正在安全复核第 {index + 1} 镜图片（有任务 ID 则查原任务）")
        result = await generate_one_image(index, position)
        if result == "ok":
            errors.append(f"第 {index + 1} 镜图片安全恢复成功")

    # At most five missing images may borrow distant successful frames. Never
    # hide a global account failure or pretend an unsubmitted circuit-breaker
    # frame was generated.
    if not global_image_stop and project.auto_black_placeholder:
        remaining = [index for index in image_indices
                     if not usable_picture(project.shots[index].image)]
        _reuse_distant_successful_images(project, store, remaining, errors)
    return project, errors
