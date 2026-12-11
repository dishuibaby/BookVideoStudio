import json
from pathlib import Path
from typing import Any, NamedTuple

from app.core import atomic_json, digest
from app.draft import DEFAULT_DISCLAIMER_OPACITY, add_project_titles, add_script_track, validate_draft
from app.image_prompt_safety import NO_READABLE_TEXT_RULE
from app.providers import API


class CoverStyle(NamedTuple):
    key: str
    name: str
    description: str
    summary: str = ""
    negative_prompt: str = ""
    title_wrap: str = "legacy"
    title_max_lines: int = 2
    inherit_project_style: bool = True
    typography: str = ""
    typeset_preset: str = ""


_CATALOG_PATH = Path(__file__).resolve().parent.parent / "assets" / "cover-styles.json"
_CATALOG_ROWS = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
_PRESETS = json.loads(_CATALOG_PATH.with_name("cover-presets.json").read_text(encoding="utf-8"))
COVER_TITLE_STYLES = [{"key": "legacy", "name": "沿用旧风格", "prompt": ""}, *_PRESETS["title"]]
COVER_FIXED_BACKGROUNDS = {
    row["key"]: f"/demos/cover-presets/{row['key']}.png" for row in _PRESETS["visual"]
}
_COVER_STYLE_DEMOS = {**COVER_FIXED_BACKGROUNDS, **{row["key"]: row["demo_url"] for row in _CATALOG_ROWS if row.get("demo_url")}}
COVER_DEMO_REFS = {
    **{key: path for key, path in COVER_FIXED_BACKGROUNDS.items()},
    **{f"t{number}": f"/demos/cover-presets/t{number}.png" for number in range(1, 9)},
    **{f"mix-{number}": f"/demos/cover-presets/mix-{number}.png" for number in range(1, 7)},
    **{key: f"/demos/cover-presets/{key}.png" for key in ("mix-t7", "mix-t8")},
}
_COVER_STYLES = tuple(
    CoverStyle(row["key"], row["name"], row["description"], str(row.get("summary") or ""),
               str(row.get("negative_prompt") or ""), row.get("title_wrap", "legacy"),
               row.get("title_max_lines", 2), row.get("inherit_project_style", row["key"] != "monochrome_gold"),
               row.get("typography", ""), row.get("typeset_preset", ""))
    for row in [
        *_CATALOG_ROWS,
        *({**row, "inherit_project_style": False, "title_wrap": "preserve"} for row in _PRESETS["visual"]),
    ]
)


def _merged_cover_styles(custom_styles: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = [
        {
            **style._asdict(),
            "preview_image": "",
            "demo_url": _COVER_STYLE_DEMOS.get(style.key, ""),
            "fixed_background": style.key in COVER_FIXED_BACKGROUNDS,
            "is_custom": False,
        }
        for style in _COVER_STYLES
    ]
    by_key = {item["key"]: idx for idx, item in enumerate(merged)}
    for raw in custom_styles or []:
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key") or "").strip()
        name = str(raw.get("name") or "").strip()
        desc = str(raw.get("description") or "").strip()
        if not key or not name or not desc:
            continue
        prior = merged[by_key[key]] if key in by_key else {}
        entry = {
            "key": key,
            "name": name,
            "summary": str(raw.get("summary") or "").strip(),
            "description": desc,
            "negative_prompt": str(raw.get("negative_prompt") or ""),
            "title_wrap": raw.get("title_wrap", "legacy"),
            "title_max_lines": raw.get("title_max_lines", 2),
            "inherit_project_style": raw.get("inherit_project_style", key != "monochrome_gold"),
            "typography": raw.get("typography", prior.get("typography", "")),
            "typeset_preset": raw.get("typeset_preset", prior.get("typeset_preset", "")),
            "preview_image": str(raw.get("preview_image") or "").strip(),
            "demo_ref": str(raw.get("demo_ref") or ""),
            "demo_url": COVER_DEMO_REFS.get(raw.get("demo_ref")) or _COVER_STYLE_DEMOS.get(key, ""),
            "fixed_background": key in COVER_FIXED_BACKGROUNDS,
            "is_custom": True,
        }
        if key in by_key:
            merged[by_key[key]] = entry
        else:
            by_key[key] = len(merged)
            merged.append(entry)
    return merged


def resolve_cover_style(raw, custom_styles: list[dict[str, Any]] | None = None) -> CoverStyle:
    value = str(raw or "").strip()
    for item in _merged_cover_styles(custom_styles):
        if value in (item["key"], item["name"]):
            return CoverStyle(*(item[field] for field in CoverStyle._fields))
    return _COVER_STYLES[0]


def cover_style_options(custom_styles: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    return _merged_cover_styles(custom_styles)


def choose_cover_preset(pool: list[str], seed: str, field: str, fallback: str) -> str:
    """Keep an automatic pick stable through preview, retry and series handoff."""
    return pool[int(digest([seed, field])[:12], 16) % len(pool)] if pool else fallback


def cover_text_lines(text: str, style: CoverStyle, layout: dict, *, subtitle: bool = False) -> list[str]:
    raw = str(text or "").strip()
    lines = [line.strip() for line in raw.splitlines() if line.strip()]
    if len(lines) > 1:
        if layout["direction"] != "vertical" and len(lines) > style.title_max_lines:
            raise ValueError(f"横排标题最多 {style.title_max_lines} 行，请合并部分换行")
        return lines
    if not lines or layout["direction"] == "vertical" or style.title_wrap == "preserve":
        return lines
    if style.title_wrap == "legacy" and (subtitle or style.key == "monochrome_gold"):
        return lines
    threshold = 18 if subtitle else 9
    count = min(style.title_max_lines, max(1, (len(raw) + threshold - 1) // threshold))
    output = []
    while count > 1:
        midpoint = len(raw) // count
        boundaries = [index + 1 for index, char in enumerate(raw)
                      if char in "，、：？。；：！ ,!?:—|" and 2 <= index < len(raw) - 2]
        cut = min(boundaries, key=lambda value: abs(value - midpoint), default=midpoint)
        if abs(cut - midpoint) > max(2, midpoint // 2):
            cut = midpoint
        output.append(raw[:cut].strip())
        raw = raw[cut:].strip()
        count -= 1
    return [*output, raw]


def cover_typeset_font() -> Path:
    from os import environ
    fonts = Path(environ.get("WINDIR", "C:/Windows")) / "Fonts"
    candidates = (
        fonts / "msyhbd.ttc", fonts / "simhei.ttf",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    )
    for font in candidates:
        if font.is_file():
            return font
    raise ValueError("本机没有可用的中文排版字体。可使用 AI 排字，或安装微软雅黑、黑体或 Noto Sans CJK")


def typeset_cover(source: Path, destination: Path, config: dict, font_path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont, ImageOps

    with Image.open(source) as image:
        canvas = image.convert("RGB")
    if config.get("fixed_background"):
        ratios = {"3:4": (3, 4), "9:16": (9, 16), "4:3": (4, 3), "16:9": (16, 9)}
        x, y = ratios.get(config.get("ratio"), ratios["3:4"])
        short_edge = 1080 if config.get("resolution") == "1K" else 1440
        canvas = ImageOps.fit(canvas, (round(x * short_edge / min(x, y)), round(y * short_edge / min(x, y))),
                              method=Image.Resampling.LANCZOS)
    preset = (config.get("typeset_preset") or (config.get("title_style_recipe") or {}).get("typeset_preset")
              or config.get("title_style_key"))
    if preset in {item["key"] for item in _PRESETS["title"]} and config["title_layout"]["direction"] != "vertical":
        _typeset_preset(canvas, config, font_path, preset)
        canvas.save(destination, "PNG")
        return
    width, height = canvas.size
    draw = ImageDraw.Draw(canvas)
    margin = max(4, round(min(width, height) * 0.08))
    safe_top = max(margin, round(height * 0.15)) if height > width * 1.5 else margin
    safe_bottom = min(height - margin, round(height * 0.85)) if height > width * 1.5 else height - margin

    def paint(lines, layout, size, color, default_y):
        if not lines:
            return None
        vertical = layout["direction"] == "vertical"
        size = max(10, size)
        while True:
            font = ImageFont.truetype(str(font_path), size)
            step = max(1, round(size * 1.25))
            blocks = ([("\n".join(line), (len(lines) - index - 1) * step, 0) for index, line in enumerate(lines)]
                      if vertical else [(line, 0, index * step) for index, line in enumerate(lines)])
            stroke = max(1, size // 22)
            boxes = [draw.multiline_textbbox((x, y), word, font=font, spacing=0, stroke_width=stroke)
                     for word, x, y in blocks]
            left, top = min(b[0] for b in boxes), min(b[1] for b in boxes)
            box_width = max(b[2] for b in boxes) - left
            box_height = max(b[3] for b in boxes) - top
            if size <= 10 or (box_width <= width - 2 * margin and box_height <= (safe_bottom - safe_top) * 0.65):
                break
            size -= 1
        position = layout["position"]
        if position == "custom":
            x, y = width * layout["left"] / 100, height * layout["top"] / 100
        elif position == "upper-middle":
            x = (width - box_width) / 2
            y = safe_top + (safe_bottom - safe_top) * 0.10
        elif position == "lower-middle":
            x = (width - box_width) / 2
            y = safe_bottom - box_height - (safe_bottom - safe_top) * 0.10
        else:
            row, _, column = position.partition("-")
            x = margin if column == "left" else width - margin - box_width if column == "right" else (width - box_width) / 2
            y = {"top": safe_top, "middle": (safe_top + safe_bottom - box_height) / 2, "bottom": safe_bottom - box_height}.get(row, default_y)
        x = max(margin, min(x, width - margin - box_width)) - left
        y = max(safe_top, min(y, safe_bottom - box_height)) - top
        for line, dx, dy in blocks:
            draw.multiline_text((x + dx, y + dy), line, font=font, fill=color, spacing=0,
                                stroke_width=stroke, stroke_fill="#181614")
        return y + top + box_height

    color = "#F3CA77" if config["style_key"] == "monochrome_gold" else "#FFFFFF"
    title_end = paint(config["main_title_lines"], config["title_layout"], round(width * 0.105), color, height * 0.16)
    subtitle_lines = config["subtitle_lines"]
    if config["episode_tag"]:
        subtitle_lines = [*subtitle_lines, config["episode_tag"]]
    paint(subtitle_lines, config["subtitle_layout"], round(width * 0.047), "#FFFFFF",
          (title_end or height * 0.3) + margin // 2)
    canvas.save(destination, "PNG")


def _typeset_preset(canvas, config, fallback_font, key):
    import re
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    width, height = canvas.size
    draw = ImageDraw.Draw(canvas)
    unit = min(width, height)
    margin = round(unit * .09)
    serif = key in {"t4", "t5"}
    font_dir = fallback_font.parent
    family = {
        "t2": "simkai.ttf", "t3": "simli.ttf", "t4": "simsun.ttc",
        "t5": "simsun.ttc", "t6": "simkai.ttf", "t7": "simkai.ttf", "t8": "simli.ttf",
    }.get(key)
    font_path = font_dir / family if family and (font_dir / family).is_file() else fallback_font
    layout = config["title_layout"]
    align = "left" if key == "t4" else "center"
    start = height * ({"t1": .18, "t2": .17, "t3": .17, "t4": .18, "t5": .29, "t6": .17, "t7": .17, "t8": .17}[key])
    if layout["position"] == "custom":
        start = min(height * .69, max(height * .15, height * layout["top"] / 100))
        align = "custom"
    elif layout["position"] == "upper-middle":
        start = height * .20
        align = "center"
    elif layout["position"] == "lower-middle":
        start = height * .56
        align = "center"
    elif layout["position"] != "auto":
        row, _, col = layout["position"].partition("-")
        start = height * {"top": .16, "middle": .36, "bottom": .60}.get(row, start / height)
        align = col if col in {"left", "right"} else "center"

    def banner(top, bottom, color, blur=False):
        if blur:
            region = canvas.crop((0, max(0, int(top)), width, min(height, int(bottom))))
            canvas.paste(region.filter(ImageFilter.GaussianBlur(max(2, unit // 85))), (0, max(0, int(top))))
        layer = Image.new("RGBA", canvas.size)
        ImageDraw.Draw(layer).rectangle((0, top, width, bottom), fill=color)
        canvas.paste(layer, (0, 0), layer)

    def row(line, y, fraction, color, *, stroke=0, backdrop="", gradient=None):
        fragments = re.split(r"(\*\*.+?\*\*)", line)
        parts = [(part.strip("*") if part.startswith("**") else part, key in {"t6", "t7", "t8"} and part.startswith("**"))
                 for part in fragments if part]
        size = max(10, int(unit * fraction))
        while True:
            fonts = [ImageFont.truetype(str(font_path), round(size * (1.16 if marked else 1)))
                     for _, marked in parts]
            widths = [draw.textlength(part, font=font) for (part, _), font in zip(parts, fonts)]
            if sum(widths) <= width - margin * 2 or size <= 10:
                break
            size -= 2
        line_width = sum(widths)
        x = {"left": margin, "right": width - margin - line_width,
             "custom": width * layout.get("left", 10) / 100, "center": (width - line_width) / 2}[align]
        x = max(margin // 2, min(x, width - margin // 2 - line_width))
        outline = round(size * stroke)
        if backdrop == "pill":
            draw.rounded_rectangle((x - size * .52, y - size * .23, x + line_width + size * .52, y + size * 1.12),
                                   radius=round(size * .61), fill="#fffdf5")
        elif backdrop in {"pink", "red"}:
            bg = "#ce1375" if backdrop == "pink" else "#ab2024"
            draw.polygon([(x-size*.55,y+size*.03),(x-size*.32,y-size*.20),(x+line_width+size*.57,y-size*.16),
                          (x+line_width+size*.43,y+size*.90),(x-size*.66,y+size*1.04)], fill=bg)
        elif backdrop == "dark":
            banner(y - size * .20, y + size * 1.2, (10, 9, 10, 178))
        for (part, marked), font, advance in zip(parts, fonts, widths):
            fill = "#ffe440" if marked else color
            if gradient and not marked:
                from PIL import ImageColor
                mask = Image.new("L", canvas.size)
                ImageDraw.Draw(mask).text((x, y), part, font=font, fill=255, anchor="lt")
                box = mask.getbbox()
                if box:
                    palette = [ImageColor.getrgb(hex_color) for hex_color in gradient]
                    draw.text((x, y + size * .10), part, font=font, fill="#26132c", anchor="lt", stroke_width=outline + 2)
                    draw.text((x, y), part, font=font, fill=fill, anchor="lt", stroke_width=outline,
                              stroke_fill="#fff1f6" if key == "t6" else "#51330f")
                    layer = Image.new("RGB", (box[2]-box[0], box[3]-box[1]))
                    grad = ImageDraw.Draw(layer)
                    for iy in range(layer.height):
                        t = iy / max(1, layer.height - 1)
                        grad.line((0, iy, layer.width, iy), fill=tuple(round(a + (b-a)*t) for a,b in zip(*palette)))
                    canvas.paste(layer, box[:2], mask.crop(box))
            else:
                draw.text((x, y), part, font=font, fill=fill, anchor="lt", stroke_width=outline, stroke_fill="#22191a")
            x += advance
        return y + size * 1.45

    episode = config["episode_tag"]
    main = list(config["main_title_lines"])
    subtitles = list(config["subtitle_lines"])
    if key == "t1" and episode and main:
        tag = episode if episode.startswith(("(", "（")) else f"（{episode}）"
        main[-1] += tag
    if key == "t5":
        banner(start - unit*.035, start + unit*(.14*len(main) + .09*len(subtitles) + .06), (15, 20, 17, 162), blur=True)
    main_color = {"t1":"#ffe635","t2":"#fff9ed","t3":"#edc46d","t4":"#171816","t5":"#fff2d4","t6":"#f9afea",
                  "t7":"#fff4d9","t8":"#edc46d"}[key]
    gradient = {"t3":("#fff1ac","#c68b2f"), "t6":("#ffbbf5","#833fc7"), "t8":("#fff3b5","#a86420")}.get(key)
    y = start
    for line in main:
        y = row(line, y, .096 if serif else .12, main_color, stroke=0 if serif else .064, gradient=gradient)
    y += unit * .042
    for index, line in enumerate(subtitles):
        decoration = {"t1":"pill","t2":"pink","t3":"dark","t6":"red","t7":"red"}.get(key, "")
        color = "#201e1c" if key in {"t1","t4"} else "#ffe136" if key == "t6" else "#fff9e8"
        y = row(line, y, .051 if serif else .057, color, backdrop=decoration)
        if decoration:
            y += unit * .014
    if episode and key in {"t2", "t6", "t7", "t8"}:
        label = episode.strip("()（）【】")[:6]
        stamp_font = ImageFont.truetype(str(fallback_font), max(12, round(unit * .028)))
        text = "\n".join(label)
        x = width - margin * .80
        y = start + unit * .008
        draw.rounded_rectangle((x - unit*.026, y - unit*.015, x + unit*.026, y + len(label)*unit*.046),
                               radius=round(unit*.010), fill="#ae1920", outline="#f5d47e", width=2)
        draw.multiline_text((x, y), text, anchor="ma", align="center", font=stamp_font, fill="white", spacing=2)
    elif episode and key in {"t3", "t5"}:
        row(episode, height * .89 if key == "t3" else y, .034, "#edc978")


def crop_cover_to_3x4(source_path, dest_path):
    """Center-crop a 9:16 (or any) cover image into 3:4 aspect ratio and save as PNG."""
    from PIL import Image, ImageOps

    source_path = Path(source_path)
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source_path) as image:
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        w, h = rgb.size
        if w * 4 <= h * 3:
            target_w, target_h = w, max(1, round(w * 4 / 3))
        else:
            target_w, target_h = max(1, round(h * 3 / 4)), h
        cropped = ImageOps.fit(rgb, (target_w, target_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        cropped.save(dest_path, "PNG")
    return dest_path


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


def overlay_project_titles(frame, project, frame_us, total_us, disclaimer_opacity=DEFAULT_DISCLAIMER_OPACITY):
    import pyJianYingDraft as d
    from PIL import Image, ImageDraw, ImageFont

    class TitleSegments:
        def __init__(self):
            self.items = []

        def add_track(self, *_args):
            return None

        def add_segment(self, segment, name):
            self.items.append(segment)

    collector = TitleSegments()
    add_project_titles(collector, d, project, total_us, disclaimer_opacity=disclaimer_opacity)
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
        alpha = round(255 * seg.style.alpha)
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
