from __future__ import annotations
import copy
from .core import uid

DEFAULT_COMMENT_TEMPLATES = [
    {
        "id": "book_guide_1",
        "name": "书单置顶引导（经典）",
        "content": "想读《{book_name}》完整版的朋友，评论区扣“想要”或点左下角小黄车即可入手，正版精装好书，值得反复精读！",
    },
    {
        "id": "book_guide_2",
        "name": "共鸣互动引导",
        "content": "读完《{book_name}》真的很有感触，你对哪一段最有共鸣？欢迎在评论区聊聊你的想法，同款正版书已放在下方链接👇",
    },
    {
        "id": "book_guide_3",
        "name": "人物故事催更引导",
        "content": "关于{person_name}的故事，原著《{book_name}》里还有更多震撼细节！想看完整版的朋友点下方链接，评论区留言“继续”催更下集～",
    },
    {
        "id": "book_guide_4",
        "name": "干货收藏打卡引导",
        "content": "建议先收藏再慢慢看！视频里提到的核心观点全部出自《{book_name}》，想系统读一遍的朋友直接看置顶链接，评论区扣“已收”打卡！",
    },
]


def load_comment_templates(store) -> list[dict]:
    saved = store.setting("comment_templates", None) if store else None
    if isinstance(saved, list) and saved:
        out = []
        for item in saved:
            if isinstance(item, dict) and item.get("name") and item.get("content"):
                out.append({
                    "id": str(item.get("id") or uid()),
                    "name": str(item["name"]).strip(),
                    "content": str(item["content"]).strip(),
                })
        if out:
            return out
    return copy.deepcopy(DEFAULT_COMMENT_TEMPLATES)


def save_comment_templates(store, templates: list[dict]):
    store.set_setting("comment_templates", copy.deepcopy(templates))


def render_comment_guide(template_content: str, *, book_name: str = "", title: str = "", person_name: str = "") -> str:
    b = str(book_name or "").strip() or str(title or "").strip() or "这本好书"
    t = str(title or "").strip() or b
    p = str(person_name or "").strip() or "主人公"
    return (
        str(template_content or "")
        .replace("{book_name}", b)
        .replace("{title}", t)
        .replace("{person_name}", p)
        .strip()
    )
