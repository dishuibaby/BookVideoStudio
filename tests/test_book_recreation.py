"""Offline book copy review, adoption and natural paragraph workflow."""
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

workspace = Path(__file__).resolve().parent.parent
(workspace / "tmp").mkdir(exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="book-recreation-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.storyboard_state import require_current_storyboard

source = (Path(sys.argv[1]).read_text(encoding="utf-8").strip() if len(sys.argv) > 1 else
          "陈国平回到上海，刘秀琴留在东北。小军在几个老知青家借住。\n\n"
          "《年轮》让人想起老伙伴。点亮一颗小红心，正版大字本，七天无理由，视频左下角就有链接。")
draft = {
    "hooks": ["小军在上海念书时，为什么要在几个老知青家里借住？",
              "刘秀琴到了上海才知道，儿子在老伙伴家轮流住过。",
              "老知青们回城后，怎么又一起照看了同一个孩子？"],
    "paragraphs": [
        "陈国平回了上海，刘秀琴留在东北。小军去上海念书，几个老知青轮番搭手，让孩子有个落脚的地方。",
        "多年后刘秀琴才听说这些事。最让人记住的，是遇上难处时愿意腾张床、留口饭的老朋友。",
        "说起知青的聚散，《年轮》是一本可以对照着读的长篇。这段故事也容易让人想起年轻时的伙伴。",
    ],
    "titles": ["老伙伴家的那张床", "回城后还有老伙伴"],
    "cover_subtitles": ["小军借住背后的老知青情谊", "多年后才知道谁照看过孩子"],
    "video_description": "几个老知青在上海轮流照顾小军。回城多年后，他家才知道这段往事。",
    "video_tags": ["知青", "#年轮", "知青", "老朋友"],
    "voice_notes": ["刘秀琴"],
    "questions": [],
}
calls = []
scenario = "success"

assert server.book_recreation.length_target(source, {"target": "10分钟"}) == {
    "target_chars": 2800, "min_chars": 2520, "max_chars": 3080,
}


async def model(api, _system, user, scope):
    stage = scope.rsplit("/", 1)[-1]
    calls.append(stage)
    data = json.loads(user)
    if stage == "cover-titles":
        return json.dumps({"titles": ["标题甲", "标题乙", "标题丙"],
                           "cover_subtitles": ["副标题甲", "副标题乙", "副标题丙"]})
    if "reference_video" in data:
        assert data["reference_video"]["tags"] == ["老朋友", "知青", "年轮"]
        assert "asr_url" not in data["reference_video"]
    if stage == "source_review":
        assert data["source"] == source
        return json.dumps({
            "summary": "商品版本、售后和购买入口缺少依据。",
            "findings": [{"quote": "点亮一颗小红心", "risk": "固定求赞口令", "action": "删除。"}],
            "questions": ["故事是否与原著人物有关需要核实。"],
            "facts": ["陈国平返城，刘秀琴留在东北，小军在老知青家轮流借住。"],
            "mechanisms": ["先抛出借住悬念，再讲老朋友如何帮忙。"],
            "detected_profile": {
                "book_name": "年轮", "author": "梁晓声", "selling_points": "从老知青互助看一代人的友情。",
                "related_books": [{"book_name": "人世间", "author": "梁晓声"}],
            },
        })
    if stage == "analyze":
        assert data["source"] == source
        return json.dumps({
            "summary": "从孩子借住讲老知青情谊。", "audience": "经历过下乡的观众",
            "hook": "孩子为何轮流借住", "beats": ["提出借住悬念", "揭晓老友帮助"],
            "facts": ["原稿提到小军在老友家借住"], "risks": [],
            "product_gap": "大字本和购买入口待核实。",
        })
    if stage == "outline":
        assert "source" not in data and data["source_review"]["facts"]
        if scenario not in {"length", "length_failed"} and data["brief"].get("content_goal") != "pure_content":
            assert data["analysis_card"]["hook"] == "孩子为何轮流借住"
        return json.dumps({"angle": "从孩子借住切入", "beats": ["说清借住的原因", "讲老朋友接力帮助"], "closing": "回到老伙伴的情谊"})
    if stage == "write_draft":
        if "ending" in data:
            assert len(data["ending"]) <= 3 and "source" not in data
            return json.dumps({"ending": "想读更多知青故事，可以在主页橱窗看看《年轮》。"})
        if "quick_tune" in data:
            assert not {"analysis_card", "source", "source_review", "outline", "previous_draft", "reference_video"} & data.keys()
            if "只修改三个开头" in data["quick_tune"]:
                return json.dumps({"hooks": ["第一个开头", "第二个开头", "第三个开头"]})
            return json.dumps({"paragraphs": [*data["paragraphs"], "保留此次调整。"], "titles": ["不应覆盖"]})
        assert data["product_complete"] is (data["brief"].get("content_goal") == "pure_content")
        if scenario in {"length", "length_failed"}:
            target = data["length_target"]["target_chars"]
            assert target == server.book_recreation.effective_char_count(source)
            body_chars = target - 4 if scenario == "length" and data.get("length_feedback") else 2
            return json.dumps({**draft, "hooks": ["听我讲讲", "先看这里", "往下听吧"],
                               "paragraphs": ["文" * min(70, body_chars - start) for start in range(0, body_chars, 70)]})
        if scenario == "truncated":
            api.llm_finish_reason = "length"
        if scenario == "blocked":
            return json.dumps({**draft, "cover_subtitles": ["点亮一颗小红心，视频左下角就有链接。", draft["cover_subtitles"][1]]})
        return json.dumps(draft)
    if stage == "write_variants":
        return json.dumps({
            "variants": [
                {"id": "A", "label": "A版 · 身份共鸣", "variable": "身份共鸣切口", **draft},
                {"id": "B", "label": "B版 · 结果悬念", "variable": "结果悬念切口", **draft, "paragraphs": ["B版正文第一段。", "B版正文第二段。"]},
                {"id": "C", "label": "C版 · 反常识", "variable": "反常识冲突", **draft, "paragraphs": ["C版正文第一段。", "C版正文第二段。"]},
            ]
        })
    if stage == "write_series":
        return json.dumps({
            "episodes": [
                {"episode": 1, "title": "上集：老伙伴", **draft},
                {"episode": 2, "title": "下集：重逢", **draft, "paragraphs": ["下集正文第一段。", "下集正文第二段。"]},
            ]
        })
    if stage == "iterate":
        return json.dumps({
            "bottleneck": "点击转化低",
            "funnel_summary": "完播率尚可，但商品点击率偏低，商品桥承接偏生硬。",
            "single_variable_change": "把商品桥往后挪并补充生活痛点",
            "next_actions": ["在结尾前增加具体场景共鸣", "保留当前钩子不变"],
            "compliance_note": "暂无额外违规提示",
        })
    assert stage.startswith("draft_review") and len(data["draft"]["hooks"]) == 3 and data["source"] == source
    return json.dumps({"blocked": False, "summary": "已复查三个开头、正文和标题。", "findings": [], "questions": []})


def result(client, response, status="succeeded"):
    submitted = response.raise_for_status().json()
    for _ in range(250):
        task = client.get(f"/api/tasks/{submitted['task_id']}").raise_for_status().json()
        if task["status"] not in {"queued", "running", "cancelling"}:
            assert task["status"] == status, task.get("error")
            return task
        time.sleep(.02)
    raise AssertionError("Offline task did not finish")


with TestClient(server.app, base_url="http://127.0.0.1") as client, \
        patch.object(server.API, "__init__", lambda *_: None), patch.object(server.API, "llm", model):
    client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
    profile = client.post("/api/providers", json={
        "name": "Offline book fixture", "kinds": ["llm"], "model": "book-fixture",
        "base_url": "https://book-fixture.invalid/v1", "enabled_models": ["book-fixture"],
    }).raise_for_status().json()["profile"]
    no_vision = client.put("/api/settings", json={"intake_vision_model": f"{profile['id']}::book-fixture"})
    assert no_vision.status_code == 400
    vision_provider = client.post("/api/providers", json={
        "name": "封面识别测试", "kinds": ["llm"], "model": "vision-fixture",
        "base_url": "https://vision-fixture.invalid/v1", "enabled_models": ["vision-fixture"],
        "model_capabilities": {"vision-fixture": ["llm", "vision"]},
    }).raise_for_status().json()["profile"]
    vision_spec = f"{vision_provider['id']}::vision-fixture"
    model_options = client.get("/api/settings").raise_for_status().json()["whisper_models"]
    intake_defaults = client.put("/api/settings", json={
        "default_asr_engine": "doubao", "whisper_model": model_options[0]["value"],
        "intake_vision_model": vision_spec, "intake_ai_calibrate": False,
    }).raise_for_status().json()
    assert intake_defaults["default_asr_engine"] == "doubao"
    assert intake_defaults["intake_vision_model"] == vision_spec and not intake_defaults["intake_ai_calibrate"]
    project = client.post("/api/projects", json={
        "title": "自然段测试", "original_text": source, "book_name": "年轮",
        "llm_model": f"{profile['id']}::book-fixture",
        "book_recreation_brief": {"author": "梁晓声", "format": "video", "target": "按测试稿篇幅"},
    }).raise_for_status().json()["project"]
    pid = project["id"]
    route = f"/api/projects/{pid}"
    recreate = route + "/copy/recreate"
    apply = route + "/copy/apply"
    assert project["book_recreation_brief"]["author"] == "梁晓声"
    assert client.post(recreate, json={"mode": "unknown_mode"}).status_code == 400
    assert client.post(recreate, json={"source_mode": "working"}).status_code == 400
    checked = result(client, client.post(recreate, json={"mode": "check"}))
    assert calls == ["source_review"] and "copy_candidate" not in checked["result"]
    assert any("七天无理由" in f["quote"] for f in checked["result"]["book_recreation"]["source_review"]["findings"])
    assert client.post(apply, json={"task_id": checked["id"]}).status_code == 409

    generated = result(client, client.post(recreate))
    assert calls[-3:] == ["source_review", "write_draft", "draft_review"]
    assert client.get(route).json()["project"]["working_text"] == ""
    assert client.post(apply, json={"task_id": generated["id"], "hook_index": 7}).status_code == 400
    edited = client.put(route, json={"working_text": "用户已有工作稿。"}).raise_for_status().json()["project"]
    assert client.post(apply, json={"task_id": generated["id"], "updated": edited["updated"]}).status_code == 409

    scenario = "truncated"
    truncated = result(client, client.post(recreate, json={"regenerate": True}), "failed")
    assert "截断" in truncated["error"]
    assert client.post(apply, json={"task_id": truncated["id"]}).status_code == 409

    scenario = "blocked"
    blocked = result(client, client.post(recreate, json={"regenerate": True}))
    assert calls[-4:] == ["write_draft", "draft_review", "write_draft", "draft_review"]
    assert blocked["result"]["book_recreation"]["draft_review"]["blocked"]
    assert client.post(apply, json={"task_id": blocked["id"]}).status_code == 409

    scenario = "success"
    assert client.post(recreate, json={"stage": "outline", "previous_task_id": checked["id"]}).status_code == 409
    calls.clear()
    analysis = result(client, client.post(recreate, json={"stage": "analyze"}))
    assert calls == ["analyze"] and "draft" not in analysis["result"]["book_recreation"]
    assert client.post(apply, json={"task_id": analysis["id"]}).status_code == 409
    checked_source = result(client, client.post(recreate, json={
        "stage": "source_review", "regenerate": True, "previous_task_id": analysis["id"],
    }))
    assert calls == ["analyze", "source_review"]
    assert client.post(recreate, json={"stage": "draft_review", "previous_task_id": checked_source["id"]}).status_code == 409
    outline = result(client, client.post(recreate, json={"stage": "outline", "previous_task_id": checked_source["id"]}))
    assert calls == ["analyze", "source_review", "outline"]
    assert "draft" not in outline["result"]["book_recreation"]
    scenario = "blocked"
    initial = result(client, client.post(recreate, json={"stage": "write_draft", "previous_task_id": outline["id"]}))
    assert calls[-1:] == ["write_draft"] and len(calls) == 4
    assert "draft_review" not in initial["result"]["book_recreation"]
    assert client.post(apply, json={"task_id": initial["id"]}).status_code == 409
    rejected = result(client, client.post(recreate, json={"stage": "draft_review", "previous_task_id": initial["id"]}))
    assert calls[-1:] == ["draft_review"] and len(calls) == 5
    assert rejected["result"]["book_recreation"]["draft_review"]["blocked"]
    scenario = "success"
    revised = result(client, client.post(recreate, json={"stage": "write_draft", "previous_task_id": rejected["id"]}))
    generated = result(client, client.post(recreate, json={"stage": "draft_review", "previous_task_id": revised["id"]}))
    assert calls == ["analyze", "source_review", "outline", "write_draft", "draft_review", "write_draft", "draft_review"]
    assert generated["result"]["book_recreation"]["draft"]["cover_subtitles"] == draft["cover_subtitles"]
    assert client.get(route).json()["project"]["working_text"] == "用户已有工作稿。"
    chosen = "\n\n".join([draft["hooks"][1], *draft["paragraphs"]])
    adopted = client.post(apply, json={
        "task_id": generated["id"], "hook_index": 1, "updated": edited["updated"],
    }).raise_for_status().json()["project"]
    assert adopted["working_text"] == chosen and adopted["original_text"] == source
    assert adopted["video_description"] == draft["video_description"]
    assert adopted["video_tags"] == ["知青", "年轮", "老朋友"]
    assert adopted["book_author"] == "梁晓声"
    assert client.post(recreate, json={"stage": "outline", "previous_task_id": checked_source["id"]}).status_code == 409
    assert client.post(route + "/shots/split", json={"mode": "natural"}).status_code == 409
    client.post(route + "/copy/confirm", json={"updated": adopted["updated"]}).raise_for_status()
    splitted = result(client, client.post(route + "/shots/split", json={"mode": "natural"}))["result"]["project"]
    assert [s["text"].strip() for s in splitted["shots"]] == [draft["hooks"][1], *draft["paragraphs"]]
    assert "".join(s["text"] for s in splitted["shots"]) == chosen
    require_current_storyboard(server.store.load(pid))
    re_split = result(client, client.post(route + "/shots/split", json={"mode": "natural"}))
    assert "split_candidate" in re_split["result"]
    assert client.get(route).json()["project"]["shots"][0]["id"] == splitted["shots"][0]["id"]
    client.post(route + "/shots/apply-split", json={"task_id": re_split["id"]}).raise_for_status()

    current = client.get(route).json()["project"]
    alternate = client.post(apply, json={
        "task_id": generated["id"], "hook_index": 0, "updated": current["updated"],
    }).raise_for_status().json()["project"]
    assert alternate["working_text"].startswith(draft["hooks"][0])
    manual = {**draft, "cover_subtitles": ["修改后的小字", draft["cover_subtitles"][1]]}
    manual_review = result(client, client.post(recreate, json={
        "stage": "draft_review", "previous_task_id": generated["id"], "edited_draft": manual,
    }))
    assert manual_review["result"]["book_recreation"]["draft"]["cover_subtitles"][0] == "修改后的小字"
    assert client.get(route).json()["project"]["working_text"] == alternate["working_text"]
    readopted = client.post(apply, json={
        "task_id": manual_review["id"], "hook_index": 2, "updated": alternate["updated"],
    }).raise_for_status().json()["project"]
    assert readopted["working_text"].startswith(draft["hooks"][2]) and readopted["shots"]

    scenario = "length"
    longer = client.post("/api/projects", json={
        "title": "按指定目标长度", "original_text": source, "book_name": "年轮",
        "llm_model": f"{profile['id']}::book-fixture",
        "book_recreation_brief": {"target": f"{server.book_recreation.effective_char_count(source)}字"},
    }).raise_for_status().json()["project"]
    length_route = f"/api/projects/{longer['id']}/copy/recreate"
    source_result = result(client, client.post(length_route, json={"stage": "source_review"}))
    outline_result = result(client, client.post(length_route, json={"stage": "outline", "previous_task_id": source_result["id"]}))
    calls.clear()
    length_result = result(client, client.post(length_route, json={"stage": "write_draft", "previous_task_id": outline_result["id"]}))
    report = length_result["result"]["book_recreation"]
    assert calls == ["write_draft", "write_draft"]
    assert server.book_recreation.draft_length(report["draft"]) == report["source_effective_chars"]
    scenario = "length_failed"
    length_failure = result(client, client.post(length_route, json={
        "stage": "write_draft", "previous_task_id": outline_result["id"], "regenerate": True,
    }), "failed")
    assert "未达到目标范围" in length_failure["error"]

    # Test stage="auto" + metrics + quick_tune DAG reuse
    scenario = "success"
    reference_title = "几个老朋友轮流照看小军。 #知青 #年轮"
    origin = client.post("/api/projects", json={
        "title": "一键二创测试", "original_text": source, "book_name": "年轮",
        "intake_info": {"title": reference_title, "description": "", "tags": ["老朋友", "知青"],
                        "asr_url": "https://example.invalid/video"},
    }).raise_for_status().json()["project"]
    auto_doc = client.post(f"/api/projects/{origin['id']}/copy-library/send", json={
        "updated": origin["updated"], "carry_current": True,
    }).raise_for_status().json()
    auto_pid = auto_doc["document_id"]
    carried = client.get(f"/api/projects/{auto_pid}").raise_for_status().json()["project"]["source_video"]
    assert carried == {"title": reference_title, "description": reference_title, "tags": ["老朋友", "知青", "年轮"]}
    client.put(f"/api/projects/{auto_pid}", json={
        "llm_model": f"{profile['id']}::book-fixture",
        "book_recreation_brief": {"track": "biography_history"},
    }).raise_for_status()
    calls.clear()
    review_started = threading.Event()
    release_review = threading.Event()

    async def hold_review(api, system, user, scope):
        if scope.endswith("/draft_review"):
            review_started.set()
            assert await asyncio.to_thread(release_review.wait, 5)
        return await model(api, system, user, scope)

    with patch.object(server.API, "llm", hold_review):
        submission = client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"stage": "auto"})
        try:
            assert review_started.wait(5)
            job = client.get(f"/api/tasks/{submission.json()['task_id']}").raise_for_status().json()
            assert job["status"] == "running" and job["phase"] == "draft_review"
            assert job["checkpoint"]["outline"]["angle"] and job["checkpoint"]["draft"]["paragraphs"]
            assert "draft_review" not in job["checkpoint"] and job["checkpoint_revision"] >= 3
            queued = next(row for row in client.get("/api/tasks?summary=true").json()["tasks"] if row["id"] == job["id"])
            assert "checkpoint" not in queued
        finally:
            release_review.set()
        auto_res = result(client, submission)
    assert calls == ["source_review", "analyze", "outline", "write_draft", "draft_review"]
    assert auto_res["result"]["book_recreation"]["metrics"]["effective_characters"]["draft"] > 0
    lib_detail = client.get(f"/api/copy-library/{auto_pid}").raise_for_status().json()
    assert lib_detail["progress"]["overall_status"] == "ready"
    assert lib_detail["latest_report"]["draft"]["hooks"] == draft["hooks"]
    assert lib_detail["latest_report"]["draft"]["video_tags"] == ["知青", "年轮", "老朋友"]

    calls.clear()
    tuned = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": auto_res["id"], "quick_tune": "more_spoken",
    }))
    assert calls == ["write_draft"], calls
    assert "draft_review" not in tuned["result"]["book_recreation"]
    assert "copy_candidate" not in tuned["result"]
    tuned_report = tuned["result"]["book_recreation"]
    assert tuned_report["draft"]["titles"] == draft["titles"]
    assert tuned_report["draft"]["paragraphs"][-1] == "保留此次调整。"
    assert client.get(f"/api/copy-library/{auto_pid}").json()["progress"]["overall_status"] == "draft"
    calls.clear()
    hook_tune = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": tuned["id"], "quick_tune": "stronger_hook",
    }))
    assert calls == ["write_draft"]
    edited = hook_tune["result"]["book_recreation"]["draft"]
    assert edited["hooks"][1] == "第二个开头" and edited["paragraphs"] == tuned_report["draft"]["paragraphs"]
    calls.clear()
    local_change = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": hook_tune["id"], "quick_tune": "调整结尾",
        "patch_mode": "targeted_fixes",
        "fix_items": [{"id": "f-0", "quote": "保留此次调整", "instruction": "改为「局部修改」"}],
    }))
    assert calls == [] and local_change["result"]["book_recreation"]["draft"]["paragraphs"][-1] == "局部修改。"
    assert client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": "missing", "quick_tune": "更自然",
    }).status_code == 409
    assert calls == []
    calls.clear()
    result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "draft_review", "previous_task_id": tuned["id"], "regenerate": True,
    }))
    assert calls == ["draft_review"], calls
    calls.clear()
    result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": auto_res["id"], "reuse_outline": True, "regenerate": True,
    }))
    assert calls == ["write_draft"], calls
    assert tuned["result"]["book_recreation"]["quick_tune"] == "more_spoken"

    calls.clear()
    result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={
        "stage": "auto", "previous_task_id": auto_res["id"], "regenerate": True,
    }))
    assert calls == ["outline", "write_draft", "draft_review"], calls

    supplement = {"stage": "complete_product", "previous_task_id": auto_res["id"]}
    assert client.post(f"/api/projects/{auto_pid}/copy/recreate", json=supplement).status_code == 400
    client.put(f"/api/projects/{auto_pid}", json={
        "book_recreation_brief": {"selling_points": "知青故事", "purchase_entry": "主页橱窗"},
    }).raise_for_status()
    calls.clear()
    extended = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json=supplement))
    assert calls == ["write_draft", "draft_review"], calls
    assert extended["result"]["book_recreation"]["draft"]["paragraphs"][:-1] == draft["paragraphs"]
    client.put(f"/api/projects/{auto_pid}", json={
        "book_recreation_brief": {"track": "biography_history"},
    }).raise_for_status()

    # Test remaining Skill v1.2.2 modes: variants, series, self_retest, transfer, diagnose, iterate
    var_res = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "variants", "stage": "auto"}))
    assert len(var_res["result"]["book_recreation"]["variants"]) == 3
    doc_now = client.get(f"/api/projects/{auto_pid}").raise_for_status().json()["project"]
    adopted_var = client.post(f"/api/projects/{auto_pid}/copy/apply", json={
        "task_id": var_res["id"], "hook_index": 0, "variant_index": 1, "updated": doc_now["updated"],
    }).raise_for_status().json()["project"]
    assert "B版正文第一段。" in adopted_var["working_text"]

    ser_res = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "series", "stage": "auto"}))
    assert len(ser_res["result"]["book_recreation"]["episodes"]) == 2
    adopted_ep = client.post(f"/api/projects/{auto_pid}/copy/apply", json={
        "task_id": ser_res["id"], "hook_index": 0, "episode_index": 1, "updated": adopted_var["updated"],
    }).raise_for_status().json()["project"]
    assert "下集正文第一段。" in adopted_ep["working_text"]

    diag_res = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "diagnose"}))
    assert diag_res["result"]["book_recreation"]["analysis"]["hook"] == "孩子为何轮流借住"
    assert "draft" not in diag_res["result"]["book_recreation"]
    background_titles = result(client, client.post(f"/api/projects/{auto_pid}/copy/regenerate-cover-titles", json={
        "background": True, "task_id": diag_res["id"], "text": "封面标题用的工作稿。",
    }))
    assert background_titles["type"] == "book_cover_titles"
    assert background_titles["result"]["titles"] == ["标题甲", "标题乙", "标题丙"]
    assert client.get(f"/api/projects/{auto_pid}").json()["project"]["intake"]["cover_main_title"] == "标题甲"

    retest_res = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "self_retest", "stage": "auto"}))
    assert retest_res["result"]["book_recreation"]["draft"]["hooks"] == draft["hooks"]

    assert client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "transfer", "stage": "auto"}).status_code == 400
    client.put(f"/api/projects/{auto_pid}", json={
        "book_recreation_brief": {"transfer_target": "换成《曾国藩家书》的案例"},
    }).raise_for_status()
    transfer_res = result(client, client.post(f"/api/projects/{auto_pid}/copy/recreate", json={"mode": "transfer", "stage": "auto"}))
    assert transfer_res["result"]["book_recreation"]["draft"]["hooks"] == draft["hooks"]

    empty_doc = client.post("/api/copy-library", json={"title": "纯数据复盘测试"}).raise_for_status().json()
    empty_pid = empty_doc["document_id"]
    client.put(f"/api/projects/{empty_pid}", json={"llm_model": f"{profile['id']}::book-fixture"}).raise_for_status()
    iter_res = result(client, client.post(f"/api/projects/{empty_pid}/copy/recreate", json={
        "mode": "iterate",
        "publish_data": {"views": "1.5万", "product_clicks": "80", "orders": "1"},
    }))
    assert iter_res["result"]["book_recreation"]["iteration_diagnosis"]["bottleneck"] == "点击转化低"

    # Regression: switching copy model after generation/adoption must not block /copy/apply
    other_profile = client.post("/api/providers", json={
        "name": "Other copy model", "kinds": ["llm"], "model": "book-fixture-v2",
        "base_url": "https://book-fixture-v2.invalid/v1", "enabled_models": ["book-fixture-v2"],
    }).raise_for_status().json()["profile"]
    switched = client.put(f"/api/projects/{auto_pid}", json={
        "llm_models": {"copy": f"{other_profile['id']}::book-fixture-v2"},
    }).raise_for_status().json()["project"]
    applied_after_model_switch = client.post(f"/api/projects/{auto_pid}/copy/apply", json={
        "task_id": transfer_res["id"],
        "hook_index": 2,
        "cover_main_title": draft["titles"][0],
        "cover_sub_title": draft["cover_subtitles"][0],
        "updated": switched["updated"],
    }).raise_for_status().json()["project"]
    assert applied_after_model_switch["working_text"].startswith(draft["hooks"][2])
    assert applied_after_model_switch["rewrite_report"]["adopted_content_signature"]
    revision = client.post(f"/api/copy-library/{auto_pid}/versions", json={
        "name": "带发布简介的版本", "updated": applied_after_model_switch["updated"],
    }).raise_for_status().json()["version"]
    revision_detail = client.get(f"/api/copy-library/{auto_pid}/versions/{revision['id']}").raise_for_status().json()
    assert revision_detail["video_description"] == draft["video_description"]
    assert revision_detail["video_tags"] == ["知青", "年轮", "老朋友"]
    assert (revision_detail["book_name"], revision_detail["book_author"]) == ("年轮", "梁晓声")
    adopted_project = client.post(f"/api/projects/{origin['id']}/copy-library/adopt", json={
        "document_id": auto_pid, "version_id": revision["id"], "updated": auto_doc["project"]["updated"],
    }).raise_for_status().json()["project"]
    assert adopted_project["video_description"] == revision_detail["video_description"]
    assert adopted_project["video_tags"] == revision_detail["video_tags"]
    assert adopted_project["book_author"] == "梁晓声"
    guide = client.post(f"/api/projects/{origin['id']}/comment-guide/generate", json={
        "category": "faq_reply", "count": 8,
    }).raise_for_status().json()
    assert any("梁晓声" in item["text"] for item in guide["items"])

    pure = client.post("/api/projects", json={
        "title": "纯内容也提取书目", "original_text": source,
        "llm_model": f"{profile['id']}::book-fixture", "book_recreation_brief": {"content_goal": "pure_content"},
    }).raise_for_status().json()["project"]
    pure_route = f"/api/projects/{pure['id']}"
    pure_check = result(client, client.post(pure_route + "/copy/recreate", json={"stage": "source_review"}))
    detected = pure_check["result"]["book_recreation"]["source_review"]["detected_profile"]
    assert detected["selling_points"] and detected["related_books"][0]["author"] == "梁晓声"
    pure_outline = result(client, client.post(pure_route + "/copy/recreate", json={
        "stage": "outline", "previous_task_id": pure_check["id"],
    }))
    assert pure_outline["result"]["book_recreation"]["outline"]["beats"]
    assert not client.get(pure_route).json()["project"]["book_name"]

    # Legacy adopted record (without adopted_content_signature) can also switch hook after model change
    legacy_proj = server.store.load(auto_pid)
    legacy_report = dict(legacy_proj.rewrite_report)
    legacy_report.pop("adopted_content_signature", None)
    legacy_report["adopted_signature"] = "legacy-old-model-signature"
    legacy_proj.rewrite_report = legacy_report
    server.store.save(legacy_proj)
    legacy_after_save = client.get(f"/api/projects/{auto_pid}").raise_for_status().json()["project"]
    reapplied_legacy = client.post(f"/api/projects/{auto_pid}/copy/apply", json={
        "task_id": transfer_res["id"],
        "hook_index": 1,
        "updated": legacy_after_save["updated"],
    }).raise_for_status().json()["project"]
    assert reapplied_legacy["working_text"].startswith(draft["hooks"][1])

    from app.speech_safety import apply_pronunciation_map, extract_pronunciation_map, normalize_tts_text
    tts_sample = "手里攥着上海新房钥匙和2张软卧票，第2天2月12张2008年2.5元。"
    normalized_tts = normalize_tts_text(tts_sample)
    assert normalized_tts == "手里攥着上海新房钥匙和两张软卧票，第2天2月12张2008年2.5元。", normalized_tts
    pmap = extract_pronunciation_map([], tts_sample)
    assert "攥着" not in pmap
    assert apply_pronunciation_map(tts_sample, pmap) == normalized_tts

    voice_parsed = server.book_recreation.parse_voice_script({
        "voice_script": "手里攥着上海新房钥匙和两张软卧票。",
        "notes": ["2张→两张"],
    })
    assert voice_parsed["voice_script"] == "手里攥着上海新房钥匙和两张软卧票。"

    async def fake_voice_llm(*_args, **_kwargs):
        return json.dumps({
            "voice_script": "手里攥着上海新房钥匙和2张软卧票。",
            "notes": ["保留原字攥着，2张转为两张"],
        }, ensure_ascii=False)

    with patch.object(server.API, "llm", fake_voice_llm):
        voice_resp = client.post(f"/api/projects/{auto_pid}/copy/regenerate-voice-script", json={
            "text": "手里攥着上海新房钥匙和2张软卧票。",
            "instruction": "把2张改成两张",
            "background": False,
        }).raise_for_status().json()
    assert voice_resp["voice_script"] == "手里攥着上海新房钥匙和两张软卧票。"
    assert voice_resp["notes"] == ["保留原字攥着，2张转为两张"]

print(f"PASS: source of {len(source)} chars, staged recreation, reselecting and editing approved candidates, length checks, and natural paragraphs")
