import json
import math

from app.core import Project, Shot, digest
from app.dynamics import normalize_dynamics
from app.subtitle_style import validate_subtitle_style
from app.timeline import valid_timeline_speed


class ProjectDataError(ValueError):
    pass


def parse_project_snapshot(serialized: str) -> dict:
    try:
        raw = json.loads(serialized)
    except (TypeError, ValueError) as exc:
        raise ProjectDataError("项目清单 JSON 无法读取") from exc
    if not isinstance(raw, dict):
        raise ProjectDataError("项目清单不是对象，无法读取")
    return raw


def _valid_shot_id(value: object) -> bool:
    return isinstance(value, str) and bool(value)


def decode_project_snapshot(raw: dict, project_id: str, *, copy_nested=True) -> Project:
    view = {key: value for key, value in raw.items() if key in Project.__dataclass_fields__}
    view["id"] = project_id
    warnings = []
    shots = view.get("shots", [])
    if not isinstance(shots, list):
        warnings.append("shots 不是分镜列表")
        shots = []
    reserved = {item["id"] for item in shots if isinstance(item, dict) and _valid_shot_id(item.get("id"))}
    seen = set()
    repaired = set()
    valid = []
    for index, item in enumerate(shots):
        if not isinstance(item, dict):
            warnings.append(f"shots[{index}] 不是有效镜头")
            continue
        shot = {key: value for key, value in item.items() if key in Shot.__dataclass_fields__}
        shot_id = shot.get("id")
        if not _valid_shot_id(shot_id) or shot_id in seen:
            warnings.append(f"shots[{index}].id 缺失或重复")
            attempt = 0
            shot_id = digest(["shot-repair", project_id, index, attempt])[:32]
            while shot_id in reserved or shot_id in repaired:
                attempt += 1
                shot_id = digest(["shot-repair", project_id, index, attempt])[:32]
            shot["id"] = shot_id
            repaired.add(shot_id)
        seen.add(shot_id)
        valid.append(shot)
    view["shots"] = valid
    project = Project.from_dict(view, copy_nested=copy_nested)
    project._structure_warnings = warnings
    project._projected_shot_ids = repaired
    if warnings:
        project._raw_repair_source = raw
    return project


def require_valid_project(project: Project) -> None:
    if issues := project_issues(project):
        raise ProjectDataError("；".join(issues))


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def project_issues(project):
    issues = list(getattr(project, "_structure_warnings", ()))
    for field in ("width", "height", "fps"):
        value = getattr(project, field)
        if type(value) is not int or value <= 0:
            issues.append(f"{field} 必须是正整数")
    for field, valid in {
        "speed": lambda x: x > 0,
        "narration_volume": lambda x: x > 0,
        "bgm_volume": lambda x: x >= 0,
        "bgm_fade": lambda x: x >= 0,
        "audio_peak_limit_dbfs": lambda x: x <= 0,
    }.items():
        value = getattr(project, field)
        if not _number(value) or not valid(value):
            issues.append(f"{field} 超出有效范围")
    if project.bgm_mode not in ("auto_reference", "custom", "none"):
        issues.append("bgm_mode 配乐模式无效")
    if not valid_timeline_speed(project.timeline_speed):
        issues.append("整体速度须为 0.50～2.00 倍，步长为 0.05")
    if not isinstance(project.bgm, str):
        issues.append("bgm 路径必须为文本")
    if type(project.title_template_version) is not int or project.title_template_version not in (0, 1):
        issues.append("title_template_version 标题样式版本无效")
    try:
        validate_subtitle_style(project)
    except (TypeError, ValueError) as exc:
        issues.append(f"字幕样式无效：{exc}")
    ids = set()
    for index, shot in enumerate(project.shots):
        prefix = f"shots[{index}]"
        if not _valid_shot_id(shot.id) or shot.id in ids:
            issues.append(f"{prefix}.id 缺失或重复")
        else:
            ids.add(shot.id)
        if type(shot.duration_us) is not int or shot.duration_us <= 0:
            issues.append(f"{prefix}.duration_us 必须是正整数微秒")
        if not valid_timeline_speed(shot.timeline_speed):
            issues.append(f"{prefix} 单镜速度须为 0.50～2.00 倍，步长为 0.05")
        for field in ("scale", "x", "y"):
            value = getattr(shot, field)
            if not _number(value) or (field == "scale" and value <= 0):
                issues.append(f"{prefix}.{field} 构图参数无效")
        crop = shot.crop
        if (not isinstance(crop, list) or len(crop) != 4 or not all(_number(x) and 0 <= x <= 1 for x in crop)
                or not (crop[0] < crop[2] and crop[1] < crop[3])):
            issues.append(f"{prefix}.crop 裁剪坐标无效")
        for field in ("image_history", "audio_history"):
            value = getattr(shot, field)
            if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
                issues.append(f"{prefix}.{field} 必须是记录列表")
        if shot.dynamics_override is not None:
            try:
                normalize_dynamics(shot.dynamics_override)
            except (TypeError, ValueError) as exc:
                issues.append(f"{prefix}.dynamics_override {exc}")
        if not isinstance(shot.subtitles, list):
            issues.append(f"{prefix}.subtitles 必须是字幕列表")
            continue
        previous = 0
        for cue_index, cue in enumerate(shot.subtitles):
            start, end, caption = (cue.get(key) for key in ("start_us", "end_us", "text")) if isinstance(cue, dict) else (None, None, None)
            if (type(start) is not int or type(end) is not int or not previous <= start < end
                    or (type(shot.duration_us) is int and end > shot.duration_us)
                    or not isinstance(caption, str) or not caption.strip()):
                issues.append(f"{prefix}.subtitles[{cue_index}] 内容或镜内微秒区间无效")
                continue
            previous = end
    return issues
