"""Targeted tests for showcase CTA guard and copy-library source replacement sync."""
import os
from pathlib import Path
import sys
import tempfile

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(workspace / "backend"))
(workspace / "tmp").mkdir(exist_ok=True)
root = tempfile.mkdtemp(prefix="three-ux-test-", dir=workspace / "tmp")
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = root

import server
import studio_book_recreation as br
from app.core import Project


def run_tests():
    # 1. Showcase purchase_entry guardrails
    assert br.is_showcase_entry("橱窗") is True
    assert br.is_showcase_entry("主页商品橱窗") is True
    assert br.is_showcase_entry("左下角购买链接") is False
    assert br.is_showcase_entry("橱窗或左下角") is False

    guidance = br.purchase_entry_guidance({"purchase_entry": "橱窗", "content_goal": ""})
    assert "主页橱窗" in guidance
    assert "严禁出现" in guidance

    # 1a. parse_source_review strips/rewrites left-bottom CTA in closing_hook when showcase selected
    review_data = {
        "summary": "原稿合规",
        "findings": [],
        "questions": [],
        "corrections": [],
        "conflicts": [],
        "facts": ["故事发生在上世纪八十年代。"],
        "mechanisms": ["人物命运反差"],
        "detected_profile": {"book_name": "年轮", "author": "梁晓声", "selling_points": "知青岁月"},
        "hook_suggestions": {
            "opening_like_hook": "怕划走找不到可先点红心收藏",
            "closing_hook": "你当年是全家一起返程，还是先把孩子送回去的？欢迎在评论区聊聊；想读这段岁月的，可以点开视频左下角核对《年轮》的商品页。",
        },
    }
    parsed_sr = br.parse_source_review(
        review_data,
        "故事发生在上世纪八十年代。",
        {"content_goal": "", "selling_points": "知青岁月", "purchase_entry": "橱窗"},
        for_recreation=True,
    )
    closing = parsed_sr["hook_suggestions"]["closing_hook"]
    assert "左下角" not in closing, closing
    assert "主页橱窗" in closing, closing

    # 1b. parse_draft_review & local_review_after_patch block left-bottom link when showcase selected
    bad_draft = {
        "hooks": ["开头一", "开头二", "开头三"],
        "paragraphs": ["正文第一段内容。", "想读《年轮》的朋友，点击视频左下角就能看到。"],
        "titles": ["年轮岁月"],
        "cover_subtitles": ["知青返城的故事"],
        "video_description": "年轮故事分享",
        "video_tags": ["年轮"],
    }
    dr = br.parse_draft_review(
        {"blocked": False, "findings": [], "summary": "通过", "questions": []},
        bad_draft,
        {"content_goal": "", "purchase_entry": "橱窗"},
    )
    assert dr["blocked"] is True
    assert any("主页橱窗" in f["risk"] for f in dr["findings"]), dr["findings"]

    local_dr = br.local_review_after_patch(
        bad_draft,
        {"blocked": False, "findings": [], "questions": []},
        {"content_goal": "", "purchase_entry": "橱窗"},
        set(),
    )
    assert local_dr["blocked"] is True
    assert any("主页橱窗" in f["risk"] for f in local_dr["findings"]), local_dr["findings"]

    # 2. copy-library/send detects original_text updates and replaces only on confirmation
    store = server.store
    proj = Project(title="对标更新测试", original_text="第一版识别出的旧文案内容。", working_text="第一版识别出的旧文案内容。")
    store.save(proj)

    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()

        # First send creates linked copy document with old original_text
        r1 = client.post(
            f"/api/projects/{proj.id}/copy-library/send",
            json={"updated": proj.updated},
        ).raise_for_status().json()
        doc_id = r1["document_id"]
        assert "source_diff" not in r1

        doc1 = client.get(f"/api/copy-library/{doc_id}").raise_for_status().json()["project"]
        assert doc1["original_text"] == "第一版识别出的旧文案内容。"

        # Simulate re-ASR / editing original_text in StudioPage
        p_latest = store.load(proj.id)
        p_latest.original_text = "重新识别并校准后的全新对标文案内容，字数更多更完整。"
        store.save(p_latest)

        # Sending again without replace_source returns source_diff and preserves old original_text
        r2 = client.post(
            f"/api/projects/{proj.id}/copy-library/send",
            json={"updated": p_latest.updated},
        ).raise_for_status().json()
        assert r2.get("source_diff"), r2
        assert r2["source_diff"]["project_chars"] == len(p_latest.original_text.strip())
        assert r2["source_diff"]["document_chars"] == len("第一版识别出的旧文案内容。")

        doc2 = client.get(f"/api/copy-library/{doc_id}").raise_for_status().json()["project"]
        assert doc2["original_text"] == "第一版识别出的旧文案内容。"

        # Sending with replace_source=True updates original_text in copy document
        r3 = client.post(
            f"/api/projects/{proj.id}/copy-library/send",
            json={"updated": r2["project"]["updated"], "document_id": doc_id, "replace_source": True},
        ).raise_for_status().json()
        assert r3.get("source_replaced") is True
        assert "source_diff" not in r3

        doc3 = client.get(f"/api/copy-library/{doc_id}").raise_for_status().json()["project"]
        assert doc3["original_text"] == p_latest.original_text

    print("OK: all three UX fix tests passed")


if __name__ == "__main__":
    run_tests()
