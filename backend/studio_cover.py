import json
from pathlib import Path
from typing import NamedTuple

from app.core import atomic_json, digest
from app.draft import add_project_titles, add_script_track, validate_draft
from app.image_prompt_safety import NO_READABLE_TEXT_RULE
from app.providers import API


class CoverStyle(NamedTuple):
    key: str
    name: str
    description: str


_CATALOG_PATH = Path(__file__).resolve().parent.parent / "assets" / "cover-styles.json"
_COVER_STYLES = tuple(
    CoverStyle(row["key"], row["name"], row["description"])
    for row in json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
)


def resolve_cover_style(raw) -> CoverStyle:
    value = str(raw or "").strip()
    for style in _COVER_STYLES:
        if value in (style.key, style.name):
            return style
    return _COVER_STYLES[0]


def cover_style_options() -> list[dict[str, str]]:
    return [{"key": style.key, "name": style.name, "description": style.description} for style in _COVER_STYLES]


def cover_request_prompt(text):
    return text.replace("\n" + NO_READABLE_TEXT_RULE, "").replace(NO_READABLE_TEXT_RULE, "").strip()


class CoverImageAPI(API):
    async def request(self, method, path, **kwargs):
        # The shared scene adapter appends one no-text sentence. Remove that
        # exact sentence only in this cover instance, at image submission.
        body = kwargs.get("json")
        if method == "POST" and path == "images/generations" and isinstance(body, dict) and isinstance(body.get("prompt"), str):
            kwargs["json"] = {**body, "prompt": cover_request_prompt(body["prompt"])}
            if self.config.get("provider") == "stepfun":
                kwargs["json"]["text_mode"] = True
        return await super().request(method, path, **kwargs)


DEFAULT_DISCLAIMER_OPACITY = 0.26
DISCLAIMER_TRACK = "底部免责声明"


def set_export_disclaimer_opacity(draft, opacity):
    if opacity == DEFAULT_DISCLAIMER_OPACITY:
        return
    path = Path(draft) / "draft_content.json"
    if not path.is_file():
        return
    content = json.loads(path.read_text(encoding="utf-8"))
    for track in content["tracks"]:
        if track["type"] == "text" and track.get("name") == DISCLAIMER_TRACK:
            for segment in track["segments"]:
                segment.setdefault("clip", {})["alpha"] = opacity
            atomic_json(path, content)
            return


def overlay_project_titles(frame, project, frame_us, total_us, disclaimer_opacity=DEFAULT_DISCLAIMER_OPACITY):
    import pyJianYingDraft as d
    from PIL import Image, ImageDraw, ImageFont

    class TitleSegments:
        def __init__(self):
            self.items = []

        def add_track(self, *_args):
            return None

        def add_segment(self, segment, name):
            self.items.append((name, segment))

    collector = TitleSegments()
    add_project_titles(collector, d, project, total_us)
    layer = Image.new("RGBA", frame.size)
    draw = ImageDraw.Draw(layer)
    for name_track, seg in collector.items:
        timerange = seg.target_timerange
        if not timerange.start <= frame_us < timerange.start + timerange.duration:
            continue
        settings = seg.clip_settings
        size = max(8, round(seg.style.size * 6 * frame.width / 1080))
        font = ImageFont.load_default(size=size)
        for name in ("C:/Windows/Fonts/msyhbd.ttc" if seg.style.bold else "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"):
            try:
                font = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        alpha = round(255 * (disclaimer_opacity if name_track == DISCLAIMER_TRACK else settings.alpha))
        fill = tuple(round(channel * 255) for channel in seg.style.color) + (alpha,)
        stroke = tuple(round(channel * 255) for channel in seg.border.color) + (alpha,) if seg.border else None
        stroke_width = max(1, round(seg.border.width * frame.width / 5400)) if seg.border else 0
        y = (1 - settings.transform_y) * frame.height / 2
        draw.multiline_text((frame.width / 2, y), seg.text, font=font, fill=fill, anchor="mm", align="center",
                            stroke_width=stroke_width, stroke_fill=stroke)
    return Image.alpha_composite(frame.convert("RGBA"), layer).convert("RGB")


def prepend_cover_frame(draft, source, project):
    import pyJianYingDraft as d
    from PIL import Image, ImageOps

    draft = Path(draft)
    content_path = draft / "draft_content.json"
    manifest_path = draft / "hu-buddy-manifest.json"
    content = json.loads(content_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    video = next(track for track in content["tracks"] if track["type"] == "video" and track["name"] == "画面")
    first = video["segments"][0]
    original = first["target_timerange"]
    frame = min(round(1_000_000 / project.fps), original["duration"])
    cover = draft / "materials" / "studio-first-frame.png"
    with Image.open(source) as image:
        ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (project.width, project.height)).save(cover)
    script = d.ScriptFile(project.width, project.height, project.fps, maintrack_adsorb=False)
    add_script_track(script, d, d.TrackType.video, "画面")
    script.add_segment(d.VideoSegment(str(cover), d.trange(0, frame)), "画面")
    component = json.loads(script.dumps())
    segment = component["tracks"][0]["segments"][0]
    if frame < original["duration"]:
        original.update(start=frame, duration=original["duration"] - frame)
        first["source_timerange"]["start"] += frame
        first["source_timerange"]["duration"] -= frame
        video["segments"].insert(0, segment)
    else:
        video["segments"][0] = segment
    for key, entries in component["materials"].items():
        if entries:
            content["materials"].setdefault(key, []).extend(entries)
    for track in content.get("tracks", []):
        if track.get("type") == "text" and track.get("name") in ("顶部钩子标题", "开场人物名称", "底部免责声明", "封面标题"):
            for seg in track.get("segments", []):
                tr = seg.get("target_timerange")
                if isinstance(tr, dict) and tr.get("start", 0) < frame:
                    end = tr.get("start", 0) + tr.get("duration", 0)
                    if end > frame:
                        tr["start"] = frame
                        tr["duration"] = end - frame
    manifest["materials"].append({"path": "materials/" + cover.name, "sha256": digest(cover.read_bytes()), "bytes": cover.stat().st_size})
    manifest["cover_first_frame_us"] = frame
    atomic_json(content_path, content)
    atomic_json(manifest_path, manifest)
    validate_draft(draft)
    return frame
