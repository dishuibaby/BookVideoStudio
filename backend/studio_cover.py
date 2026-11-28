import json
from pathlib import Path
from typing import NamedTuple

from app.core import atomic_json, digest
from app.draft import add_project_titles, validate_draft
from app.image_prompt_safety import NO_READABLE_TEXT_RULE
from app.providers import API


class CoverStyle(NamedTuple):
    key: str
    name: str
    description: str


_COVER_STYLES: tuple[CoverStyle, ...] = (
    CoverStyle(
        "paper_ink",
        "撕纸书卷",
        "上方呈现契合文案的主题大片场景，下半部分为手工撕边宣纸底纹；大号粗笔书法主标题分两行居中排版（第一行墨黑、第二行深红高亮），主标题旁侧紧跟小号分集标签与一枚朱红古风印章，底部居中排布简洁小号副标题",
    ),
    CoverStyle(
        "gold_3d",
        "立体金字",
        "宏大纵深感的主题场景铺底，中上部排版超大3D鎏金立体书法主标题（两行错落换行、厚重暗影与微光），主标题紧邻旁侧/下方配小号分集标签，标签下方以深色水墨笔刷条衬托清晰白色副标题",
    ),
    CoverStyle(
        "epic_red",
        "史诗冲击",
        "戏剧张力强的高质感主题画面铺底，画面顶部排版厚重金红渐变两行大字主标题，主标题尾部紧跟同行小号分集标签，主标题正下方单行紧凑排布高对比副标题",
    ),
    CoverStyle(
        "portrait_pop",
        "人物纪实",
        "以契合文案的核心人物或故事主体特写为主视觉，画面中下部排版超大高对比撞色描边艺术字主标题（支持两行换行）及旁侧分集标签，正下方紧跟醒目亮黄黑描边副标题",
    ),
    CoverStyle(
        "red_badge",
        "山河红签",
        "大气壮阔的主题场景构图，画面上部排版耀眼3D立体金字两行主标题，主标题旁侧/正下方紧跟一枚醒目红底白字圆角方框分集标签，下方紧接一行清晰精炼的白色描边副标题",
    ),
    CoverStyle(
        "auto_style",
        "随项目画风",
        "完全遵循当前项目所选画风的视觉气质，自动设计最具点击率的封面构图、醒目两行艺术字主标题、主标题旁分集标签与清晰副标题",
    ),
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


def overlay_project_titles(frame, project, frame_us, total_us):
    import pyJianYingDraft as d
    from PIL import Image, ImageDraw, ImageFont

    class TitleSegments:
        def __init__(self):
            self.items = []

        def add_track(self, *_args):
            return None

        def add_segment(self, segment, _name):
            self.items.append(segment)

    collector = TitleSegments()
    add_project_titles(collector, d, project, total_us)
    layer = Image.new("RGBA", frame.size)
    draw = ImageDraw.Draw(layer)
    for seg in collector.items:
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
        alpha = round(255 * settings.alpha)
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
    script.add_track(d.TrackType.video, "画面")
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
