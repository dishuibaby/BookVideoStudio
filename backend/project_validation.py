import math

from app.dynamics import normalize_dynamics
from app.subtitle_style import validate_subtitle_style


class ProjectDataError(ValueError):
    pass


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def project_issues(project):
    issues = []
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
        if not isinstance(shot.id, str) or not shot.id or shot.id in ids:
            issues.append(f"{prefix}.id 缺失或重复")
        else:
            ids.add(shot.id)
        if type(shot.duration_us) is not int or shot.duration_us <= 0:
            issues.append(f"{prefix}.duration_us 必须是正整数微秒")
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
