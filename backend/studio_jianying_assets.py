"""Use cached or built-in Jianying assets (effects, filters, transitions, animations, fonts)."""
import copy
import json
import re
import shutil
from pathlib import Path

from app.core import atomic_json

BUILTIN_EFFECT_IDS: dict[str, str] = {
    "下雨滴落": "7679671253166230811",
    "云雾消散": "7597370665112685848",
    "水滴模糊": "7399497074204593448",
    "秋叶遮罩": "7545799264513985816",
}

BUILTIN_VISUAL_ASSETS: dict[str, list[dict[str, str]]] = {
    "fonts": [],
    "effect": [
        {"value": "萤火", "label": "萤火"},
        {"value": "下雨滴落", "label": "下雨滴落"},
        {"value": "云雾消散", "label": "云雾消散"},
        {"value": "水滴模糊", "label": "水滴模糊"},
        {"value": "秋叶遮罩", "label": "秋叶遮罩"},
    ],
    "filter": [
        {"value": "国风电影", "label": "国风电影"},
        {"value": "电影感增强", "label": "电影感增强"},
        {"value": "电影慢镜", "label": "电影慢镜"},
        {"value": "自然增色", "label": "自然增色"},
    ],
    "transition": [
        {"value": "叠化", "label": "叠化"},
        {"value": "模糊", "label": "模糊"},
        {"value": "叠加", "label": "叠加"},
        {"value": "雾化", "label": "雾化"},
    ],
    "animation": [],
}


def asset_choices(root):
    merged = {key: list(items) for key, items in BUILTIN_VISUAL_ASSETS.items()}
    if not root:
        return merged
    path = Path(root) / "visual-index.json"
    if not path.is_file():
        return merged
    cached = json.loads(path.read_text(encoding="utf-8"))
    for key in merged:
        seen = {item["value"] for item in merged[key]}
        for item in cached.get(key) or []:
            val = item.get("value") if isinstance(item, dict) else None
            if val and val not in seen:
                merged[key].append(item)
                seen.add(val)
    return merged


def enable_cached_fonts(root):
    from app import subtitle_style

    fonts = asset_choices(root)["fonts"]
    subtitle_style.SUBTITLE_FONT_KEYS = subtitle_style.SUBTITLE_FONT_KEYS.union(item["value"] for item in fonts)


def sync_jianying_cache(user_data, destination):
    """Copy only playable music and assets mapped to a known draft resource."""
    import pyJianYingDraft as jy

    source = Path(user_data).resolve()
    target = Path(destination).resolve()
    if target.is_relative_to(source) or source.is_relative_to(target):
        raise ValueError("素材目录须与剪映缓存分开")
    visual = {"fonts": [], "effect": [], "filter": [], "transition": [], "animation": []}

    def copy_file(path, relative):
        dest = (target / relative).resolve()
        if not dest.is_relative_to(target) or path.is_symlink():
            raise ValueError("素材路径越界")
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)

    music = {}
    for path in sorted((source / "Cache" / "music").glob("*.mp3")):
        if not path.is_file() or path.stat().st_size < 512:
            continue
        with path.open("rb") as input_file:
            header = input_file.read(3)
        if not (header.startswith(b"ID3") or (len(header) > 1 and header[0] == 255 and header[1] & 224 == 224)):
            continue
        copy_file(path, Path("music") / path.name)
        music[path.name] = path.stem
    for path in sorted((source / "Resources" / "Font").glob("*")):
        if path.suffix.lower() in (".ttf", ".otf") and path.stem in jy.FontType.__members__:
            copy_file(path, Path("fonts") / path.name)
            visual["fonts"].append({"value": path.stem, "label": path.stem})

    cache = source / "Cache" / "effect"
    for key, directory, enum in (
        ("effect", "effects", jy.VideoSceneEffectType),
        ("filter", "filters", jy.FilterType),
        ("transition", "transitions", jy.TransitionType),
        ("animation", "animations", jy.GroupAnimationType),
    ):
        for member in enum:
            ids = [str(member.value.resource_id), str(member.value.effect_id)]
            package = next((cache / item for item in ids if re.fullmatch(r"[0-9]+", item) and (cache / item).is_dir()), None)
            if not package:
                continue
            for path in package.rglob("*"):
                if path.is_file():
                    copy_file(path, Path(directory) / package.name / path.relative_to(package))
            visual[key].append({"value": member.name, "label": member.name.replace("_", " ")})
    atomic_json(target / "music-index.json", music)
    atomic_json(target / "visual-index.json", visual)
    return {"music": len(music), **{key: len(items) for key, items in visual.items()}}


def _build_video_effect_json(effect_name: str, jy) -> dict:
    from pyJianYingDraft.video_segment import VideoEffect

    if effect_name in jy.VideoSceneEffectType.__members__:
        return VideoEffect(jy.VideoSceneEffectType[effect_name]).export_json()
    eid = BUILTIN_EFFECT_IDS.get(effect_name)
    if not eid:
        raise ValueError(f"不支持的画面特效：{effect_name}")
    base = copy.deepcopy(VideoEffect(jy.VideoSceneEffectType.萤火).export_json())
    base["name"] = effect_name
    base["effect_id"] = eid
    base["resource_id"] = eid
    return base


def apply_visual_assets(draft, selection):
    if not any(selection.values()):
        return
    import pyJianYingDraft as jy
    from pyJianYingDraft.animation import SegmentAnimations, VideoAnimation
    from pyJianYingDraft.video_segment import Filter, Transition

    path = Path(draft) / "draft_content.json"
    script = json.loads(path.read_text(encoding="utf-8"))
    materials = script["materials"]
    track = next(item for item in script["tracks"] if item["type"] == "video" and item["name"] == "画面")
    existing_animations = {item["id"] for item in materials.get("material_animations", [])}
    segments = track["segments"]

    for idx, segment in enumerate(segments):
        refs = segment.setdefault("extra_material_refs", [])
        if selection.get("effect"):
            effect_json = _build_video_effect_json(selection["effect"], jy)
            materials.setdefault("video_effects", []).append(effect_json)
            refs.append(effect_json["id"])
        if selection.get("filter") and selection["filter"] in jy.FilterType.__members__:
            flt = Filter(jy.FilterType[selection["filter"]].value, 100.0)
            materials.setdefault("filters", []).append(flt.export_json())
            refs.append(flt.global_id)
        if (
            selection.get("transition")
            and idx < len(segments) - 1
            and selection["transition"] in jy.TransitionType.__members__
        ):
            trans = Transition(jy.TransitionType[selection["transition"]])
            materials.setdefault("transitions", []).append(trans.export_json())
            refs.append(trans.global_id)
        if selection.get("animation") and selection["animation"] in jy.GroupAnimationType.__members__:
            animation = SegmentAnimations()
            animation.add_animation(
                VideoAnimation(
                    jy.GroupAnimationType[selection["animation"]],
                    0,
                    segment["target_timerange"]["duration"],
                )
            )
            refs[:] = [ref for ref in refs if ref not in existing_animations]
            materials.setdefault("material_animations", []).append(animation.export_json())
            refs.append(animation.animation_id)
    atomic_json(path, script)
