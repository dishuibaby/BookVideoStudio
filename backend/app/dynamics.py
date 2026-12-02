"""图片动态的共享规则：按已核实的 Storybound 1.21.0 草稿参数导出。"""
from __future__ import annotations
import math

DEFAULT_ANIMATIONS = {
    name: name.replace('_II', ' II') for name in (
        '缩放', '缩放_II', '左拉镜', '右拉镜', '向左缩小', '向右缩小',
        '形变左缩', '形变右缩', '上下分割', '左右分割', '向左下降', '向右下降',
        '旋转缩小', '旋转上升', '翻转', '形变缩小', '回弹伸缩', '滑滑梯',
        '四格滑动', '百叶窗', '抖入放大')
}
try:
    import pyJianYingDraft as _jy
    ANIMATIONS = {m.name: m.name.replace('_', ' ') for m in _jy.GroupAnimationType}
except Exception:
    ANIMATIONS = dict(DEFAULT_ANIMATIONS)
KEYFRAME_MOTIONS = {
    'zoom_in': '推近', 'zoom_out': '拉远', 'kenburns_up': '推近＋上抬',
    'kenburns_down': '推近＋下压', 'pan_left': '左移', 'pan_right': '右移',
}


def default_dynamics():
    return {'animation': ['缩放'], 'motion': [], 'strength': 1.0}


def normalize_dynamics(config):
    if not isinstance(config, dict):
        raise ValueError('图片动态模板必须是有效配置')
    result = {}
    for field, allowed, default in (
        ('animation', ANIMATIONS, ['缩放']), ('motion', KEYFRAME_MOTIONS, [])
    ):
        raw = config.get(field, default)
        if raw is None or raw == '' or raw == 'none':
            raw = []
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list) or len(raw) > 100:
            raise ValueError('动态效果列表无效或过长')
        pool = []
        for name in raw:
            if name in ('', 'none', None):
                continue
            if not isinstance(name, str) or name not in allowed:
                raise ValueError('不支持的动态效果：' + str(name))
            pool.append(name)
        result[field] = pool
    strength = config.get('strength', 1.0)
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength) or not .5 <= strength <= 2:
        raise ValueError('运镜强度应在 0.5～2.0 倍之间')
    result['strength'] = float(strength)
    return result


def legacy_as_dynamics(shot):
    """用户明确采用新设置时，提供对应选项；打开旧项目不会调用此转换。"""
    return {'animation': ['缩放'] if shot.motion == 'reference_zoom' else [],
            'motion': [shot.motion] if shot.motion in KEYFRAME_MOTIONS else [], 'strength': 1.0}


def resolve_dynamics(shot, project=None, index=0):
    config = shot.dynamics_override
    source = '本镜设置'
    if config is None:
        config = getattr(project, 'dynamics_template', None)
        source = '全片模板'
    if config is None:
        return {'source': '旧版设置', 'legacy': True, 'motion': shot.motion, 'animation': '', 'strength': 1.0}
    config = normalize_dynamics(config)
    pick = lambda key: config[key][index % len(config[key])] if config[key] else ''
    motion = pick('motion')
    return {'source': source, 'legacy': False, 'motion': motion,
            'animation': '' if motion else pick('animation'), 'strength': config['strength']}


def dynamics_label(shot, project=None, index=0):
    resolved = resolve_dynamics(shot, project, index)
    if resolved['legacy']:
        name = '剪映缩放' if shot.motion == 'reference_zoom' else KEYFRAME_MOTIONS.get(shot.motion, '静止')
        return '旧版设置 · ' + name
    name = KEYFRAME_MOTIONS.get(resolved['motion']) or ANIMATIONS.get(resolved['animation'], '静止')
    if resolved['motion']:
        name += f" · {resolved['strength']:g} 倍"
    return resolved['source'] + ' · ' + name


def motion_keyframes(name, strength, base=1.0, x=0.0, y=0.0):
    """值为相对用户构图的起止值；时间由导出器统一使用 0 和片段时长。"""
    zoom, kb_zoom, pos = .15 * strength, .20 * strength, .06 * strength
    if name == 'zoom_in': return {'uniform_scale': (base, base * (1 + zoom))}
    if name == 'zoom_out': return {'uniform_scale': (base * (1 + zoom), base)}
    if name in ('kenburns_up', 'kenburns_down'):
        sign = 1 if name == 'kenburns_up' else -1
        return {'uniform_scale': (base, base * (1 + kb_zoom)), 'position_y': (y, y + sign * pos)}
    if name in ('pan_left', 'pan_right'):
        sign = 1 if name == 'pan_left' else -1
        return {'uniform_scale': (base * (1 + zoom), base * (1 + zoom)),
                'position_x': (x + sign * pos, x - sign * pos)}
    return {}


def fade_keyframes(duration, first, last):
    frames = []
    if first: frames += [(0, 0.0), (min(800_000, duration // 3), 1.0)]
    if last: frames += [(duration - min(1_800_000, duration // 3), 1.0), (duration, 0.0)]
    return frames


def apply_dynamics(segment, shot, project, index, duration, base):
    import pyJianYingDraft as d
    resolved = resolve_dynamics(shot, project, index)
    if resolved['legacy']:
        return False
    if resolved['motion']:
        for prop, values in motion_keyframes(resolved['motion'], resolved['strength'], base, shot.x, shot.y).items():
            for time, value in zip((0, duration), values):
                segment.add_keyframe(getattr(d.KeyframeProperty, prop), time, value)
        for time, value in fade_keyframes(duration, index == 0, index == len(project.shots) - 1):
            segment.add_keyframe(d.KeyframeProperty.alpha, time, value)
    elif resolved['animation']:
        segment.add_animation(getattr(d.GroupAnimationType, resolved['animation']), duration=duration)
    return True


def preview_values(shot, project, index, t):
    resolved = resolve_dynamics(shot, project, index)
    values = {'uniform_scale': 1.0, 'position_x': shot.x, 'position_y': shot.y, 'alpha': 1.0}
    if not resolved['motion']:
        return values  # 原生动画由剪映绘制，本地仅显示构图，不伪造资源曲线。
    t = max(0, min(1, t))
    for prop, (a, b) in motion_keyframes(resolved['motion'], resolved['strength'], x=shot.x, y=shot.y).items():
        values[prop] = a + (b - a) * t
    duration = shot.duration_us
    if project is not None and duration > 0:
        if index == 0:
            values['alpha'] = min(1, t * duration / max(1, min(800_000, duration // 3)))
        if index == len(project.shots) - 1:
            values['alpha'] = min(values['alpha'], (1 - t) * duration / max(1, min(1_800_000, duration // 3)))
    return values
