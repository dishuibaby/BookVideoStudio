"""Explicit black-frame fallback for a small number of failed image shots.

Nothing in this module runs automatically. Callers must show the affected
shot numbers to the user and pass ``confirmed=True`` after an affirmative
choice. Only image fields/history are changed; narration, audio, subtitles,
duration, motion, crop, and every other timing field remain untouched.
"""
from __future__ import annotations

import os
from io import BytesIO
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

from .core import digest, now, uid
from .image_quality import usable_picture


class BlackPlaceholderConfirmationRequired(ValueError):
    """Raised when code attempts to add placeholders without user consent."""


MIN_PLACEHOLDER_FAILURES = 2
MAX_PLACEHOLDER_SHOTS = 3


def apply_emergency_placeholder(project, store, index, *, reason="生图多级恢复最终兜底"):
    """Create one clearly-labelled fallback frame without changing narration.

    This is deliberately separate from the user-confirmed black placeholder
    flow.  It is used only after the bounded automatic recovery chain has
    exhausted its options, and it never replaces an existing usable image.
    """
    index = int(index)
    if index < 0 or index >= len(project.shots):
        raise IndexError("兜底图镜头编号超出项目范围")
    shot = project.shots[index]
    if usable_picture(shot.image):
        return None
    width, height = int(project.width), int(project.height)
    if width <= 0 or height <= 0:
        raise ValueError("项目画布尺寸无效，无法生成兜底图")
    directory = store.project_dir(project) / "images" / "placeholders"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{shot.id}-{uid()[:8]}-fallback.png"
    metadata = PngInfo()
    metadata.add_text("hu_buddy_placeholder", "emergency")
    metadata.add_text("hu_buddy_project", project.id)
    metadata.add_text("hu_buddy_shot", shot.id)
    output = BytesIO()
    Image.new("RGB", (width, height), (24, 24, 28)).save(output, "PNG", pnginfo=metadata)
    path.write_bytes(output.getvalue())
    record = {
        "path": str(path), "source": "automatic_fallback_placeholder",
        "placeholder": True, "fallback_level": 5, "status": "automatic_fallback",
        "created": now(), "reason": str(reason)[:700], "width": width, "height": height,
        "input_hash": digest({"project": project.id, "shot": shot.id,
                               "width": width, "height": height, "kind": "emergency"}),
    }
    shot.image = str(path)
    shot.image_hash = record["input_hash"]
    shot.image_history.append(record)
    shot.status = "自动兜底图（可在画廊重生）"
    project.touch()
    store.save(project)
    return record


def is_black_placeholder(shot):
    """Return whether the current shot image is an explicit app placeholder."""

    path = getattr(shot, "image", "")
    if not path or not Path(path).is_file():return False
    current = next((item for item in reversed(getattr(shot, "image_history", []))
                    if item.get("path") == path), {})
    if current.get("placeholder") is True and current.get("source") == "black_placeholder":
        return True
    try:
        with Image.open(path) as source:
            return source.info.get("hu_buddy_placeholder") == "black"
    except (OSError, ValueError):
        return False


def missing_image_indices(project):
    """Zero-based shot indices that still need a real image or placeholder."""

    return [index for index, shot in enumerate(project.shots)
            if not usable_picture(shot.image)]


def image_failure_summary(project):
    """Return JSON-safe details for every currently missing image shot."""

    result = []
    for index in missing_image_indices(project):
        shot = project.shots[index]
        # Count only the uninterrupted failure run at the tail of complete
        # image history.  A successful/imported image between two failures
        # resets the threshold even if that file is later removed externally.
        failures = []
        for item in reversed(shot.image_history):
            if item.get("source") != "generation_failure":
                break
            failures.append(item)
        failures.reverse()
        latest = shot.image_history[-1] if shot.image_history else {}
        last = failures[-1] if failures else (
            latest if latest.get("source") == "generation_skipped" else {}
        )
        recent = failures[-MIN_PLACEHOLDER_FAILURES:]
        result.append({
            "shot_index": index + 1,
            "shot_id": shot.id,
            "status": shot.status,
            "reason": last.get("reason", "尚未生成图片"),
            "detail": last.get("detail", ""),
            "failure_kind": last.get("failure_kind", "missing_image"),
            "retry_count": len(failures),
            "submitted": last.get("submitted"),
            "not_submitted": bool(
                last.get("source") == "generation_skipped"
                and last.get("submitted") is False
            ),
            "latest_failure_skippable": bool(last.get("skippable")),
            "can_use_black_placeholder": bool(
                (last.get("skippable")
                 and last.get("submitted") is True
                 and last.get("failure_kind") == "image_asset_unavailable")
                or (len(recent) == MIN_PLACEHOLDER_FAILURES
                    and all(
                        item.get("skippable")
                        and item.get("submitted") is True
                        and item.get("failure_kind") == "content_review"
                        for item in recent
                    ))
            ),
        })
    return result


def black_placeholder_candidates(project, indices=None):
    """Validate a selected 1–3 shot fallback against submitted failures.

    Existing black placeholders count toward the per-project maximum.  This
    helper accepts a selected subset so three genuinely rejected shots may be
    handled while later circuit-breaker shots remain pending and unsubmitted.
    """

    missing = set(missing_image_indices(project))
    selected = sorted(missing if indices is None else missing.intersection(
        int(index) for index in indices
    ))
    existing = sum(1 for shot in project.shots if is_black_placeholder(shot))
    if not selected or existing + len(selected) > MAX_PLACEHOLDER_SHOTS:
        return []
    summaries = {item["shot_index"] - 1: item for item in image_failure_summary(project)}
    result = [summaries.get(index) for index in selected]
    if any(not item or not item["can_use_black_placeholder"] for item in result):
        return []
    return result


def eligible_black_placeholder_failures(project):
    """Return all missing shots only when the explicit fallback is allowed.

    The user-facing promise is deliberately narrow: one to three images, each
    with at least two explicit, provider-confirmed skippable failures.  A
    network/auth/uncertain failure, an unattempted image, or a larger failed
    batch must keep the project paused for diagnosis instead of silently
    turning into black frames.
    """

    return black_placeholder_candidates(project)


def _write_black_png(path, width, height, project_id, shot_id):
    metadata = PngInfo()
    metadata.add_text("hu_buddy_placeholder", "black")
    metadata.add_text("hu_buddy_project", project_id)
    metadata.add_text("hu_buddy_shot", shot_id)
    output = BytesIO()
    Image.new("RGB", (width, height), (0, 0, 0)).save(output, "PNG", pnginfo=metadata)
    # Keep the staging name short.  Appending a full UUID to the already long
    # final filename can cross Windows MAX_PATH in a nested project directory,
    # even though the final placeholder path itself is valid.
    temporary = path.with_name("." + uid()[:12] + ".part")
    try:
        temporary.write_bytes(output.getvalue())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def apply_black_placeholders(project, store, indices=None, *, confirmed=False,
                             reason="用户明确选择跳过本镜生图"):
    """Fill selected missing shots with exact-size pure-black PNG files.

    ``indices`` are zero-based. Existing valid images are never overwritten.
    The project is saved once after all files have been written. The returned
    records include one-based shot numbers for direct display in the UI.
    """

    if confirmed is not True:
        raise BlackPlaceholderConfirmationRequired(
            "需要用户明确确认后，才能用黑色占位画面跳过缺图"
        )
    width, height = int(project.width), int(project.height)
    if width <= 0 or height <= 0 or width > 16384 or height > 16384:
        raise ValueError("项目画布尺寸无效，无法生成占位图")
    selected = missing_image_indices(project) if indices is None else sorted(set(int(i) for i in indices))
    if any(index < 0 or index >= len(project.shots) for index in selected):
        raise IndexError("占位图镜头编号超出项目范围")
    selected = [index for index in selected if not usable_picture(project.shots[index].image)]
    eligible = black_placeholder_candidates(project, selected)
    if selected and len(eligible) != len(selected):
        raise ValueError(
            "黑色占位仅允许全项目最多 3 镜，且每镜必须确实提交并连续两次被平台内容审核拒绝"
        )
    directory = store.project_dir(project) / "images" / "placeholders"
    directory.mkdir(parents=True, exist_ok=True)
    applied = []
    for index in selected:
        shot = project.shots[index]
        if usable_picture(shot.image):continue
        path = directory / f"{shot.id}-{uid()[:8]}-black.png"
        _write_black_png(path, width, height, project.id, shot.id)
        record = {
            "path": str(path),
            "source": "black_placeholder",
            "placeholder": True,
            "status": "explicit_user_fallback",
            "created": now(),
            "reason": str(reason)[:700],
            "width": width,
            "height": height,
            "input_hash": digest({"project": project.id, "shot": shot.id,
                                  "width": width, "height": height, "kind": "black"}),
        }
        shot.image = str(path)
        shot.image_hash = record["input_hash"]
        shot.image_history.append(record)
        shot.status = "黑色占位（待在剪映替换）"
        applied.append({"shot_index": index + 1, "shot_id": shot.id, **record})
    if applied:
        project.touch()
        store.save(project)
    return applied
