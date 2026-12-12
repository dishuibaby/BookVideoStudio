from __future__ import annotations
import copy
import random
from .core import uid

COMMENT_GUIDE_CATEGORIES = [
    {"key": "attached_cart", "label": "已挂商品 · 置顶指路", "desc": "已挂车/商品卡时直接置顶指路"},
    {"key": "showcase_no_cart", "label": "未挂车 · 主页橱窗", "desc": "没挂车时引导点头像进主页橱窗"},
    {"key": "recommend_reason", "label": "具体推荐理由", "desc": "置顶评论下补充这本书的必看理由"},
    {"key": "faq_reply", "label": "读者提问快捷回复", "desc": "回答书名/版本/价格/适不适合长辈"},
    {"key": "series_live", "label": "看下集 / 置顶 / 直播", "desc": "导流上下集、主页置顶视频或直播"},
    {"key": "pinned_followup", "label": "置顶下补充配图", "desc": "补人物看点与实拍封面图提示"},
]

DEFAULT_COMMENT_TEMPLATES = [
    # 1. 已挂商品，用置顶评论指路 (1-6)
    {"id": "cart_1", "category": "attached_cart", "name": "置顶指路 · 点商品卡看", "content": "这条视频说的是《{book_name}》，点视频里的商品卡就能看到。"},
    {"id": "cart_2", "category": "attached_cart", "name": "置顶指路 · 回答是哪本", "content": "有朋友问是哪本书，书名叫《{book_name}》。视频里挂的是这一本。"},
    {"id": "cart_3", "category": "attached_cart", "name": "置顶指路 · 点进看目录", "content": "想看看这本书讲了哪些内容，可以点视频里的《{book_name}》看目录。"},
    {"id": "cart_4", "category": "attached_cart", "name": "置顶指路 · 核对版本", "content": "视频里翻的是《{book_name}》{edition}，商品卡里放的也是这个版本。"},
    {"id": "cart_5", "category": "attached_cart", "name": "置顶指路 · 看整本完整版", "content": "视频只讲了{chapter}。对这段感兴趣的朋友，可以点商品卡看看整本书。"},
    {"id": "cart_6", "category": "attached_cart", "name": "置顶指路 · 看版式与试读图", "content": "想先看看版式的朋友，可以点开《{book_name}》的商品详情，里面有实拍内页／试读图。"},

    # 2. 作品没挂车，主页有可见橱窗 (7-14)
    {"id": "showcase_1", "category": "showcase_no_cart", "name": "橱窗三步走 · 头像进橱窗", "content": "有朋友问书名，是《{book_name}》。点击我的头像，进入主页【商品橱窗】就能看到。"},
    {"id": "showcase_2", "category": "showcase_no_cart", "name": "橱窗定位 · 认准封面出版社", "content": "视频里的同款是《{book_name}》，点击我的头像 → 进入主页【商品橱窗】，认准{publisher}版就行。"},
    {"id": "showcase_3", "category": "showcase_no_cart", "name": "橱窗直达 · 箭头路径版", "content": "从这条视频点击我的头像 → 进入主页 → 点【商品橱窗】→ 找《{book_name}》，就是这一版。"},
    {"id": "showcase_4", "category": "showcase_no_cart", "name": "橱窗置顶 · 放在最前面", "content": "给刚来的朋友留个指路：《{book_name}》。点击我的头像进入主页【商品橱窗】，这期讲的同款就放在最前面。"},
    {"id": "showcase_5", "category": "showcase_no_cart", "name": "橱窗防迷路 · 认准作者出版社", "content": "橱窗里书有点多，点击我的头像进入主页【商品橱窗】后，找《{book_name}》，认准{author}／{publisher}就好。"},
    {"id": "showcase_6", "category": "showcase_no_cart", "name": "橱窗配图 · 对照封面找", "content": "我把封面也放在这条评论里了。点击我的头像进入主页【商品橱窗】找《{book_name}》，对照封面就容易认。"},
    {"id": "showcase_7", "category": "showcase_no_cart", "name": "橱窗区分 · 今天这期按完整书名", "content": "今天这条讲的是《{book_name}》，点击我的头像进入主页【商品橱窗】，按完整书名找就行。"},
    {"id": "showcase_8", "category": "showcase_no_cart", "name": "橱窗核对 · 看清版本规格", "content": "这期用的是《{book_name}》{edition}，点击我的头像进入主页【商品橱窗】就可以核对规格。"},

    # 3. 补一个具体的推荐理由 (15-22)
    {"id": "reason_1", "category": "recommend_reason", "name": "推荐理由 · 冲着人物看章节", "content": "如果你是冲着{person_name}来的，可以先看《{book_name}》的{chapter}，视频里没展开的细节，那一章讲得更完整。"},
    {"id": "reason_2", "category": "recommend_reason", "name": "推荐理由 · 顺着时间线读懂因果", "content": "想弄清这件事的前因后果，可以看看《{book_name}》。顺着读就能把来龙去脉和时间线串起来。"},
    {"id": "reason_3", "category": "recommend_reason", "name": "推荐理由 · 书中还有更多故事", "content": "这条视频只讲了其中一个片段。《{book_name}》还写到了更多相关人物和经历，喜欢的朋友可以接着看。"},
    {"id": "reason_4", "category": "recommend_reason", "name": "推荐理由 · 人物与事件好对上", "content": "刚开始看这类题材的朋友，可以先翻《{book_name}》前面的目录和人物脉络，人物和事件比较容易对上。"},
    {"id": "reason_5", "category": "recommend_reason", "name": "推荐理由 · 适合零碎时间读", "content": "想找一本能零碎时间读的，可以看看《{book_name}》。它按篇幅写一个个具体故事，可以挑感兴趣的先读。"},
    {"id": "reason_6", "category": "recommend_reason", "name": "推荐理由 · 按主题翻目录", "content": "如果你在找相关主题的读物，可以先看看《{book_name}》的目录，正好能系统对照着读。"},
    {"id": "reason_7", "category": "recommend_reason", "name": "推荐理由 · 给长辈看内页字号", "content": "想给家里长辈挑书的朋友，可以先看一下{edition}的内页排版和字号，拿他们平时看的书对照一下最直观。"},
    {"id": "reason_8", "category": "recommend_reason", "name": "推荐理由 · 先翻目录再决定", "content": "有朋友问值不值得买，建议先看自己对不对这个主题感兴趣，先点开《{book_name}》翻翻目录试读再决定。"},

    # 4. 有读者问了，就按问题回复 (23-32)
    {"id": "faq_1", "category": "faq_reply", "name": "答：问书名", "content": "这本叫《{book_name}》，作者是{author}，你按完整书名找就行。"},
    {"id": "faq_2", "category": "faq_reply", "name": "答：问哪一版", "content": "我视频里拿的是{publisher}出的{edition}，封面上有清晰书名标识，可以对照一下。"},
    {"id": "faq_3", "category": "faq_reply", "name": "答：问单册还是套装", "content": "视频讲的是其中关键一段。商品卡/橱窗里标注了单册或全套，点进商品页可以看包含哪几本。"},
    {"id": "faq_4", "category": "faq_reply", "name": "答：问多少钱", "content": "价格以你点开商品页看到的为准，可以顺手看一下运费和到手价。"},
    {"id": "faq_5", "category": "faq_reply", "name": "答：问适不适合爸妈", "content": "如果爸妈平时喜欢看这类故事或传记，可以先给他们看看《{book_name}》的目录和内页字号，比较好读进去。"},
    {"id": "faq_6", "category": "faq_reply", "name": "答：问从哪章开始看", "content": "如果是看完这条视频来的，直接翻到{chapter}就行，{person_name}的故事从那里开始讲。"},
    {"id": "faq_7", "category": "faq_reply", "name": "答：问是不是原文", "content": "视频里这段是我根据《{book_name}》{chapter}整理的。想看书里的完整写法，可以翻那一章。"},
    {"id": "faq_8", "category": "faq_reply", "name": "答：说找不到入口", "content": "书名先发你：《{book_name}》，{author}著。点我头像进主页商品橱窗就能看到。"},
    {"id": "faq_9", "category": "faq_reply", "name": "答：问还有没有货", "content": "这版的库存以商品页为准。你要找视频同款的话，认准《{book_name}》{publisher}版。"},
    {"id": "faq_10", "category": "faq_reply", "name": "答：商品已下架", "content": "更新一下，这个版本的商品链接已经下架了。想找同款的话，可以记下《{book_name}》和{publisher}。"},

    # 5. 引导看下集、置顶视频或直播 (33-38)
    {"id": "series_1", "category": "series_live", "name": "导流下集 · 下集已更新头像进主页", "content": "下集已更新，点击我的头像进入主页找《{episode_title}》，接着讲后面的转折。"},
    {"id": "series_2", "category": "series_live", "name": "导流全集 · 下集已更新置顶有书名", "content": "下集已更新！点击我的头像进入主页，置顶视频就是《{episode_title}》，结尾有完整书名和版本说明。"},
    {"id": "series_3", "category": "series_live", "name": "导流评测 · 主页置顶翻目录", "content": "想知道《{book_name}》值不值得读的朋友，点击我的头像进入主页置顶视频，里面我翻给大家看了目录和几页内文。"},
    {"id": "series_4", "category": "series_live", "name": "导流上集 · 回看前因后果", "content": "刚来的朋友可以先点击我的头像进入主页看《{episode_title}》，{person_name}的来龙去脉都在那条里。"},
    {"id": "series_5", "category": "series_live", "name": "导流下集 · 认准封面接着看", "content": "上集讲起因，下集已更新！点击我的头像进入主页，找封面写着「{episode_title}」的那条接着看。"},
    {"id": "series_6", "category": "series_live", "name": "导流下集 · 顺带引导橱窗", "content": "这集没讲完，下集已更新！点击我的头像进入主页就能接着看；想带回原著《{book_name}》的朋友，主页【商品橱窗】也有。"},

    # 6. 置顶评论下的补充回复 (39-40)
    {"id": "followup_1", "category": "pinned_followup", "name": "置顶补充 · 人物与相关章节", "content": "补一句，很多朋友是冲着{person_name}来的。这本《{book_name}》还讲到了更多相关人物和结局，最相关的是{chapter}。"},
    {"id": "followup_2", "category": "pinned_followup", "name": "置顶补充 · 补发封面图对照", "content": "补张视频里这本书的封面。书名是《{book_name}》，{publisher}版，大家找书时可以对照一下。"},
    {"id": "followup_3", "category": "pinned_followup", "name": "置顶补充 · 目录重点章节", "content": "顺便标一下重点章节：对{person_name}经历感兴趣的朋友，可以直接从{chapter}往后翻。"},
    {"id": "followup_4", "category": "pinned_followup", "name": "置顶补充 · 阅读门槛说明", "content": "这本《{book_name}》语言很通俗，不晦涩，每天睡前看个十几页就能读进去。"},
    {"id": "followup_5", "category": "pinned_followup", "name": "置顶补充 · 送长辈/家人参考", "content": "如果是买给家里长辈看的，推荐选字号更大的{edition}，平时看着不费眼。"},
    {"id": "followup_6", "category": "pinned_followup", "name": "置顶补充 · 主页合集指路", "content": "同系列故事我整理在主页合集里了，喜欢《{book_name}》这类真实故事的朋友可以顺着看。"},
]


def load_comment_templates(store) -> list[dict]:
    saved = store.setting("comment_templates", None) if store else None
    if isinstance(saved, list) and saved:
        out = []
        for item in saved:
            if isinstance(item, dict) and item.get("name") and item.get("content"):
                out.append({
                    "id": str(item.get("id") or uid()),
                    "category": str(item.get("category") or "attached_cart").strip(),
                    "name": str(item["name"]).strip(),
                    "content": str(item["content"]).strip(),
                })
        if out:
            return out
    return copy.deepcopy(DEFAULT_COMMENT_TEMPLATES)


def save_comment_templates(store, templates: list[dict]):
    store.set_setting("comment_templates", copy.deepcopy(templates))


def render_comment_guide(
    template_content: str,
    *,
    book_name: str = "",
    title: str = "",
    person_name: str = "",
    author: str = "",
    publisher: str = "",
    edition: str = "",
    chapter: str = "",
    episode_title: str = "",
) -> str:
    b = str(book_name or "").strip() or str(title or "").strip() or "这本好书"
    t = str(title or "").strip() or b
    p = str(person_name or "").strip() or "主人公"
    a = str(author or "").strip() or "作者"
    pub = str(publisher or "").strip() or "正版出版社"
    ed = str(edition or "").strip() or "原版"
    ch = str(chapter or "").strip() or "相关章节"
    ep = str(episode_title or "").strip() or t
    return (
        str(template_content or "")
        .replace("{book_name}", b)
        .replace("[书名]", b)
        .replace("[完整书名]", b)
        .replace("{title}", t)
        .replace("{person_name}", p)
        .replace("[人物]", p)
        .replace("{author}", a)
        .replace("[作者]", a)
        .replace("{publisher}", pub)
        .replace("[出版社]", pub)
        .replace("{edition}", ed)
        .replace("[版本]", ed)
        .replace("{chapter}", ch)
        .replace("[章节]", ch)
        .replace("{episode_title}", ep)
        .replace("[下集标题]", ep)
        .replace("[上集标题]", ep)
        .strip()
    )


def sample_comment_templates(
    templates: list[dict],
    category: str = "",
    count: int = 4,
    exclude_ids: list[str] | None = None,
) -> list[dict]:
    pool = [item for item in templates if not category or item.get("category") == category]
    if not pool:
        pool = list(templates)
    excluded = {str(x) for x in (exclude_ids or []) if x}
    fresh = [item for item in pool if str(item.get("id") or "") not in excluded]
    seen_before = [item for item in pool if str(item.get("id") or "") in excluded]
    if len(fresh) >= count:
        return random.sample(fresh, count)
    picked = list(fresh)
    random.shuffle(picked)
    need = count - len(picked)
    if need > 0 and seen_before:
        picked.extend(random.sample(seen_before, min(need, len(seen_before))))
    return picked
