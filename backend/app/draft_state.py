"""Track adopted draft inputs independently of generation requests/history."""
from pathlib import Path

from .core import Project, digest


_SUBTITLE_FIELDS = tuple(name for name in Project.__dataclass_fields__ if name.startswith("subtitle_"))


def draft_content_hash(project):
    keys = (
        "title", "width", "height", "fps", "dynamics_template", "bgm", "bgm_mode",
        "audio_mix_preset", "narration_volume", "bgm_volume", "bgm_fade",
        "audio_peak_limit_dbfs", "cover_title", "title_template_version",
        "hook_title", "hook_title_enabled", "person_name", "person_name_enabled",
        "disclaimer_text", "disclaimer_enabled",
    )
    content = {key: getattr(project, key) for key in keys + _SUBTITLE_FIELDS}
    if project.timeline_speed != 1:
        content["timeline_speed"] = project.timeline_speed
    content["subtitle_first_frame"] = False
    shot_keys = ("id", "image", "audio", "duration_us", "motion", "dynamics_override",
                 "fit", "scale", "x", "y", "crop", "subtitles")
    content["shots"] = [
        {key: getattr(shot, key) for key in shot_keys}
        | ({"timeline_speed": shot.timeline_speed} if shot.timeline_speed != 1 else {})
        for shot in project.shots
    ]
    # Managed imports are immutable, but detect externally replaced/deleted media too.
    paths = [project.bgm] + [path for shot in project.shots for path in (shot.image, shot.audio)]
    files = {}
    for path in paths:
        if not path or path in files:
            continue
        try:
            stat = Path(path).stat()
            files[path] = [stat.st_size, stat.st_mtime_ns]
        except OSError:
            files[path] = None
    content["files"] = files
    return digest(content)


def draft_needs_repack(project):
    if not project.exports:
        return False
    latest = project.exports[-1]
    if latest.get("content_hash"):
        return latest["content_hash"] != draft_content_hash(project)
    # An older export with unknown inputs remains conservatively pending.
    return latest.get("revision") != project.revision


def seed_legacy_export_hash(project):
    if not project.exports:
        return False
    latest = project.exports[-1]
    if not latest.get("content_hash") and latest.get("revision") == project.revision:
        latest["content_hash"] = draft_content_hash(project)
        return True
    return False


def latest_draft_exists(project):
    if not project.exports:
        return False
    path = Path(project.exports[-1].get("path") or "")
    return path.is_dir() and (path / "draft_content.json").is_file()
