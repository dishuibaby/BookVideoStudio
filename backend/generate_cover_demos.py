"""Build the title and mixed cover demos from the installed visual examples."""

from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from studio_cover import cover_typeset_font, typeset_cover


def main():
    out = Path(__file__).resolve().parents[1] / "frontend/public/demos/cover-presets"
    font = cover_typeset_font()
    titles = [
        ("t1", "#1e1e1e", "岁月长河", ["二十年的守望", "背后藏着什么真相"], "上集"),
        ("t2", "#f5f0e6", "苏东坡", ["一生三起三落", "活成千古第一人"], ""),
        ("t3", "#111111", "孤城奇案", ["一夜之间风云突变"], "（下集）"),
        ("t4", "#f9f8f4", "“道德经篇”", ["人过五十后", "如何化解内耗"], ""),
        ("t5", "#2f352e", "【庄子】", ["人生最大的智慧", "在于情绪稳定"], ""),
        ("t6", "#161b22", "一代宗师", ["救亿万人却隐姓埋名"], "上集"),
        ("t7", "#233342", "老天爷的**十大工程**", ["前五名更离谱"], "上集"),
        ("t8", "#263b52", "中国一生必去的", ["十个地方"], "上集"),
    ]
    mixed = [
        ("v1", "t1", "岁月长河", ["二十年的守望", "背后藏着什么真相"], "上集"),
        ("v2", "t2", "于谦", ["一生清白", "何以在风雨中守城"], "上集"),
        ("v3", "t6", "一代宗师", ["留在时光里的人"], ""),
        ("v4", "t4", "“道德经篇”", ["人过五十后", "如何化解内耗"], ""),
        ("v5", "t5", "【庄子】", ["人生最大的智慧", "在于情绪稳定"], ""),
        ("v6", "t6", "中国仙境", ["老天爷的**十大工程**", "前五名更离谱"], "上集"),
    ]

    def render(source, destination, style, title, subtitles, tag):
        layout = {"direction": "horizontal", "position": "auto"}
        typeset_cover(source, destination, {
            "style_key": "paper_ink", "title_style_key": style, "main_title_lines": [title],
            "subtitle_lines": subtitles, "episode_tag": tag, "title_layout": layout,
            "subtitle_layout": layout, "fixed_background": True, "ratio": "3:4", "resolution": "1K",
        }, font)

    with TemporaryDirectory(dir=out.parents[3] / "tmp") as temporary:
        blank = Path(temporary) / "title-background.png"
        for style, color, title, subtitles, tag in titles:
            Image.new("RGB", (1080, 1440), color).save(blank)
            render(blank, out / f"{style}.png", style, title, subtitles, tag)
        for number, (visual, style, title, subtitles, tag) in enumerate(mixed, 1):
            render(out / f"{visual}.png", out / f"mix-{number}.png", style, title, subtitles, tag)
        for key, title, subtitles in [
            ("t7", "老天爷的**十大工程**", ["前五名更离谱"]),
            ("t8", "中国一生必去的", ["十个地方"]),
        ]:
            render(out / "v6.png", out / f"mix-{key}.png", key, title, subtitles, "上集")
        layout = {"direction": "horizontal", "position": "auto"}
        typeset_cover(out / "v3.png", out.parent / "cover-styles/documentary_space.png", {
            "style_key": "documentary_space", "main_title_lines": ["十七年以后", "他终于回来了"],
            "subtitle_lines": ["一段被岁月藏起的往事"], "episode_tag": "",
            "title_layout": layout, "subtitle_layout": layout,
            "fixed_background": True, "ratio": "3:4", "resolution": "1K",
        }, font)


if __name__ == "__main__":
    main()
