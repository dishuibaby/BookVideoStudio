import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

WORKSPACE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WORKSPACE / "backend"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = tempfile.mkdtemp(prefix="cover-pools-", dir=WORKSPACE / "tmp")
import server


def task_result(client, response):
    task_id = response.raise_for_status().json()["task_id"]
    for _ in range(180):
        task = client.get(f"/api/tasks/{task_id}").raise_for_status().json()
        if task["status"] not in {"queued", "running", "cancelling"}:
            assert task["status"] == "succeeded", task
            return task["result"]
        time.sleep(.025)
    raise AssertionError("cover task did not complete")


def main():
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        template = json.loads((WORKSPACE / "frontend/public/templates/cover-style-import.json").read_text(encoding="utf-8"))
        create = client.post("/api/cover-styles/import", json=template).raise_for_status().json()["summary"]
        assert all(result == {"added": 1, "unchanged": 0} for result in create.values())
        repeat = client.post("/api/cover-styles/import", json=template).raise_for_status().json()["summary"]
        assert all(result == {"added": 0, "unchanged": 1} for result in repeat.values())
        conflict = {**template, "cover_styles": [{**template["cover_styles"][0], "key": "must-not-persist"}],
                    "title_styles": [{**template["title_styles"][0], "name": "冲突"}]}
        assert client.post("/api/cover-styles/import", json=conflict).status_code == 409
        catalog = client.get("/api/cover-styles").json()
        assert not any(style["key"] == "must-not-persist" for style in catalog["cover_styles"])
        assert client.post("/api/cover-title-styles", json={"name": "自定义标题", "prompt": "以浅金突出一句短语"}).status_code == 200
        alternate_track = next(key for key in server.CATEGORIES if key != "general")
        settings = client.put("/api/cover-styles/pools", json={
            "default": {"visual": ["v6"], "title": ["t6"]},
            "tracks": {alternate_track: {"visual": ["v4", "v5"], "title": ["t4", "t5"]}},
        }).raise_for_status().json()
        assert client.get("/api/settings").json()["cover_style_pools"] == settings["cover_style_pools"]
        assert client.put("/api/cover-styles/pools", json={"default": {"title": ["invalid"]}}).status_code == 400
        parent = client.post("/api/projects", json={"title": "上集", "category": alternate_track}).raise_for_status().json()["project"]
        child = client.post("/api/projects", json={
            "title": "下集", "category": "general", "parent_project_id": parent["id"],
        }).raise_for_status().json()["project"]
        parent_route = f"/api/projects/{parent['id']}/cover"
        child_route = f"/api/projects/{child['id']}/cover"
        defaults = client.get(parent_route + "/styles").raise_for_status().json()
        assert defaults["style_key"] in {"v4", "v5"} and defaults["title_style_key"] in {"t4", "t5"}
        assert client.get(parent_route + "/styles").json() == defaults
        child_styles = client.get(child_route + "/styles").json()
        assert child_styles == {**defaults, "inherited": True, "series_name": "上集"}
        client.put(parent_route + "/draft", json={"style_key": "v2", "title_style_key": "t3"}).raise_for_status()
        assert client.get(child_route + "/styles").json()["style_key"] == "v2"
        assert client.get(child_route + "/styles").json()["title_style_key"] == "t3"

        config = {"title_style_key": "t6", "text_mode": "fixed",
                  "main_title": "古桥故事", "subtitle": "风雨之中", "ratio": "3:4", "resolution": "1K"}
        with patch.object(server, "get_image_profile", side_effect=AssertionError("fixed called cloud")):
            preview = client.post(child_route + "/prompt-preview", json=config).raise_for_status().json()
            assert "古风工笔绘卷" in preview["prompt"] and "烫金立体" not in preview["prompt"]
            task = task_result(client, client.post(child_route + "/generate", json={
                **config, "preview_signature": preview["signature"],
            }))
        with Image.open(task["path"]) as image:
            assert image.size == (1080, 1920)
        with Image.open(task["cover_image_3x4"]) as image:
            assert image.size == (1080, 1440)
        saved = task["project"]["cover_config"]
        assert (saved["style_key"], saved["text_mode"]) == ("v2", "fixed")
        assert saved["main_title_input"] == config["main_title"]

        def model(_project, *, require_text):
            return {"id": "fixture", "model": "image", "provider": "openai", "require_text": require_text}

        async def render(_api, prompt, _negative, _ratio, _resolution, directory, _scope, **_):
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / "fake-base.png"
            shutil.copyfile(WORKSPACE / "frontend/public/demos/cover-presets/v2.png", target)
            requests.append(prompt)
            return {"path": str(target)}

        requests = []
        with (
            patch.object(server, "get_image_profile", model),
            patch.object(server.API, "__init__", return_value=None),
            patch.object(server.API, "image", render),
        ):
            for mode in ("typeset", "ai"):
                sample = task_result(client, client.post(child_route + "/generate", json={**config, "text_mode": mode}))
                assert sample["project"]["cover_config"]["text_mode"] == mode
        assert "只生成不含文字的底图" in requests[0]
        assert "古风工笔绘卷" in requests[1] and "金属金渐变主标题" not in requests[1]
        scene_sample = (WORKSPACE / "frontend/public/demos/cover-presets/v6.png").read_bytes()
        form = {"file": ("山河.jpg.png", scene_sample, "image/png")}
        upload = client.post("/api/cover-backgrounds", files=form).raise_for_status().json()["background"]
        assert client.post("/api/cover-backgrounds", files=form).json()["background"]["id"] == upload["id"]
        assert len(client.get("/api/cover-backgrounds").json()["backgrounds"]) == 1
        assert client.get(upload["url"]).headers["content-type"] == "image/png"
        assert client.post("/api/cover-backgrounds", files={"file": ("bad.png", b"bad", "image/png")}).status_code == 400
        client.put(parent_route + "/draft", json={"style_key": "paper_ink", "title_style_key": "t8"}).raise_for_status()
        free = task_result(client, client.post(child_route + "/generate", json={
            **config, "background_id": upload["id"],
        }))
        assert free["project"]["cover_config"]["background_id"] == upload["id"]
        assert free["project"]["cover_config"]["style_key"] == "paper_ink"
        background_route = "/api/cover-backgrounds/" + upload["id"]
        renamed = client.put(background_route, json={"name": "测试更名"}).raise_for_status().json()["background"]
        assert renamed["name"] == "测试更名" and renamed["id"] == upload["id"]
        assert client.get("/api/cover-backgrounds").json()["backgrounds"][0]["name"] == "测试更名"
        client.delete(background_route).raise_for_status()
        assert not client.get("/api/cover-backgrounds").json()["backgrounds"]
        assert client.get(free["project"]["cover_url"]).status_code == 200
        assert client.post(child_route + "/prompt-preview", json={**config, "background_id": upload["id"]}).status_code == 400
        assert client.put(background_route, json={"name": "不可改名"}).status_code == 404
        restored = client.post("/api/cover-backgrounds", files=form).raise_for_status().json()["background"]
        assert restored["id"] == upload["id"] and restored["name"] == "测试更名"
        custom_key = template["title_styles"][0]["key"]
        client.put(parent_route + "/draft", json={"style_key": "v2", "title_style_key": custom_key}).raise_for_status()
        custom = task_result(client, client.post(child_route + "/generate", json=config))
        assert custom["project"]["cover_config"]["typeset_preset"] == ""
        reply = client.post(child_route + "/prompt-preview", json={**config, "text_mode": "unavailable"})
        assert reply.status_code == 400
    print("PASS: stable cover pools, series inheritance, manual override, fixed, typeset and AI routing")


def test_integrated_cover_styles_and_no_text():
    def model(_project, *, require_text):
        model_calls.append(require_text)
        return {"id": "fixture", "model": "image", "provider": "openai"}

    async def render(api, prompt, _negative, _ratio, _resolution, directory, _scope, **_):
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "plain-result.png"
        shutil.copyfile(WORKSPACE / "frontend/public/demos/cover-presets/v2.png", target)
        requests.append((type(api), prompt))
        return {"path": str(target)}

    requests, model_calls = [], []
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        catalog = client.get("/api/cover-styles").raise_for_status().json()["cover_styles"]
        demos = {style["key"]: style for style in catalog if style["key"].startswith("demo_")}
        assert len(demos) == 23
        for style in demos.values():
            assert style["description"] and style["typography"] and not style["fixed_background"]
            with Image.open(WORKSPACE / "frontend/public" / style["demo_url"].lstrip("/")) as image:
                assert image.size == (540, 720)

        parent = client.post("/api/projects", json={"title": "合并画风上集"}).raise_for_status().json()["project"]
        child = client.post("/api/projects", json={
            "title": "合并画风下集", "parent_project_id": parent["id"],
        }).raise_for_status().json()["project"]
        parent_route = f"/api/projects/{parent['id']}/cover"
        route = f"/api/projects/{child['id']}/cover"
        client.put(parent_route + "/draft", json={"style_key": "v2", "title_style_key": "t3"}).raise_for_status()
        assert client.get(route + "/styles").json()["style_key"] == "v2"
        style = demos["demo_blue_green_landscape"]
        payload = {"style_key": style["key"], "main_title": "山水之间", "subtitle": "字样不应上图", "episode_tag": "分集样例"}
        with (
            patch.object(server, "get_image_profile", model),
            patch.object(server.API, "__init__", return_value=None),
            patch.object(server.API, "image", render),
        ):
            response = client.post(route + "/prompt-preview", json={**payload, "title_style_key": "t1"}).raise_for_status().json()
            assert style["typography"] in response["prompt"] and "山水之间" in response["prompt"]
            legacy = client.post(route + "/prompt-preview", json={**payload, "title_style_key": "t2"}).raise_for_status().json()
            assert response["signature"] == legacy["signature"]
            plain = {**payload, "text_mode": "none", "main_title": "一\n二\n三\n四"}
            client.put(route + "/draft", json=plain).raise_for_status()
            assert client.get(route + "/styles").json()["style_key"] == style["key"]
            preview = client.post(route + "/prompt-preview", json=plain).raise_for_status().json()
            assert server.COVER_NO_TEXT in preview["prompt"] and style["description"] in preview["prompt"]
            assert all(text not in preview["prompt"] for text in (style["typography"], "字样不应上图", "分集样例"))
            assert preview["main_title_lines"] == preview["subtitle_lines"] == []
            result = task_result(client, client.post(route + "/generate", json={**plain, "preview_signature": preview["signature"]}))
        assert model_calls == [True, True, False, False, False]
        assert len(requests) == 1 and requests[0][0] is server.API
        config = result["project"]["cover_config"]
        assert config["text_mode"] == "none" and config["main_title"] == config["subtitle"] == config["episode_tag"] == ""
        assert config["main_title_input"] == plain["main_title"]
        assert Path(result["cover_image"]).read_bytes() == (WORKSPACE / "frontend/public/demos/cover-presets/v2.png").read_bytes()


def test_cover_style_deletion():
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        template = json.loads((WORKSPACE / "frontend/public/templates/cover-style-import.json").read_text(encoding="utf-8"))
        client.post("/api/cover-styles/import", json=template).raise_for_status()
        custom_key = template["title_styles"][0]["key"]
        alternate_track = next(key for key in server.CATEGORIES if key != "general")
        project = client.post("/api/projects", json={"title": "封面删除测试", "category": alternate_track}).raise_for_status().json()["project"]
        cover_route = f"/api/projects/{project['id']}/cover"
        config = {"style_key": "v2", "title_style_key": custom_key, "text_mode": "fixed", "main_title": "古桥故事"}
        custom = task_result(client, client.post(cover_route + "/generate", json=config))
        client.put(cover_route + "/draft", json=config).raise_for_status()
        client.put("/api/cover-styles/default", json={"key": "v2"}).raise_for_status()
        client.put("/api/cover-styles/pools", json={
            "default": {"visual": ["v2", "v6"], "title": [custom_key, "t6"]},
            "tracks": {alternate_track: {"visual": ["v2"], "title": [custom_key]}},
        }).raise_for_status()
        client.delete("/api/cover-styles/v2").raise_for_status()
        client.delete(f"/api/cover-title-styles/{custom_key}").raise_for_status()
        client.delete("/api/cover-title-styles/legacy").raise_for_status()
        visual_key = template["cover_styles"][0]["key"]
        client.delete(f"/api/cover-styles/{visual_key}").raise_for_status()
        catalog = client.get("/api/settings").raise_for_status().json()
        assert not {"v2", visual_key} & {style["key"] for style in catalog["cover_styles"]}
        assert not {custom_key, "legacy"} & {style["key"] for style in catalog["cover_title_styles"]}
        assert catalog["default_cover_style"] != "v2"
        assert catalog["cover_style_pools"] == {
            "default": {"visual": ["v6"], "title": ["t6"]},
            "tracks": {alternate_track: {"visual": [], "title": []}},
        }
        assert client.get(cover_route + "/styles").json() == {
            "style_key": "v6", "title_style_key": "t6", "inherited": False, "series_name": "",
        }
        assert client.delete("/api/cover-styles/v2").status_code == 404
        assert client.put("/api/cover-styles/default", json={"key": "v2"}).status_code == 400
        assert client.put("/api/cover-styles/pools", json={"default": {"title": [custom_key]}}).status_code == 400
        assert client.get(custom["project"]["cover_url"]).status_code == 200

        for endpoint, styles in (("cover-styles", "cover_styles"), ("cover-title-styles", "cover_title_styles")):
            for style in catalog[styles]:
                client.delete(f"/api/{endpoint}/{style['key']}").raise_for_status()
        empty = client.get("/api/cover-styles").raise_for_status().json()
        assert empty["cover_styles"] == empty["cover_title_styles"] == []
        styles = client.get(cover_route + "/styles").raise_for_status().json()
        assert styles["style_key"] == styles["title_style_key"] == ""
        background = (WORKSPACE / "frontend/public/demos/cover-presets/v6.png").read_bytes()
        upload = client.post("/api/cover-backgrounds", files={"file": ("cover.png", background, "image/png")})
        background_id = upload.raise_for_status().json()["background"]["id"]
        with patch.object(server, "get_image_profile", side_effect=AssertionError("fixed called cloud")):
            fallback = task_result(client, client.post(cover_route + "/generate", json={
                **config, "background_id": background_id,
            }))
        assert fallback["project"]["cover_config"]["style_key"] == "auto_style"
        assert fallback["project"]["cover_config"]["typeset_preset"] == ""


def test_cover_style_ordering_and_extract_style():
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        initial = [item["key"] for item in client.get("/api/cover-styles").raise_for_status().json()["cover_styles"]]
        assert len(initial) >= 4
        target_first, target_second = "demo_stone_inscription", "demo_warm_craft"
        assert target_first in initial and target_second in initial
        reordered = client.put("/api/cover-styles/order", json={"keys": [target_first, target_second]}).raise_for_status().json()
        keys_after = [item["key"] for item in reordered["cover_styles"]]
        assert keys_after[:2] == [target_first, target_second]
        assert set(keys_after) == set(initial) and len(keys_after) == len(initial)
        assert client.get("/api/cover-styles").raise_for_status().json()["cover_styles"][0]["key"] == target_first
        assert client.put("/api/cover-styles/order", json={"keys": ["missing_style_key"]}).status_code == 400

        assert client.put(f"/api/cover-styles/{target_second}/visibility", json={"hidden": "yes"}).status_code == 400
        assert client.put("/api/cover-styles/missing_style_key/visibility", json={"hidden": True}).status_code == 404
        hidden_res = client.put(f"/api/cover-styles/{target_second}/visibility", json={"hidden": True}).raise_for_status().json()
        assert hidden_res["hidden"] is True and target_second in hidden_res["hidden_cover_styles"]
        assert next(s for s in hidden_res["cover_styles"] if s["key"] == target_second)["hidden"] is True
        client.put("/api/cover-styles/pools", json={"default": {"visual": [target_second]}, "tracks": {}}).raise_for_status()
        auto_proj = client.post("/api/projects", json={"title": "隐藏不抽选测试"}).raise_for_status().json()["project"]
        assert client.get(f"/api/projects/{auto_proj['id']}/cover/styles").raise_for_status().json()["style_key"] != target_second
        shown_res = client.put(f"/api/cover-styles/{target_second}/visibility", json={"hidden": False}).raise_for_status().json()
        assert shown_res["hidden"] is False and target_second not in shown_res["hidden_cover_styles"]
        assert client.get(f"/api/projects/{auto_proj['id']}/cover/styles").raise_for_status().json()["style_key"] == target_second
        client.put("/api/cover-styles/pools", json={"default": {"visual": []}, "tracks": {}}).raise_for_status()

        client.delete(f"/api/cover-styles/{target_first}").raise_for_status()
        after_delete = client.get("/api/cover-styles").raise_for_status().json()
        assert after_delete["cover_styles"][0]["key"] == target_second
        assert target_first not in after_delete["cover_style_order"]
        assert target_first not in after_delete["hidden_cover_styles"]

        proj = client.post("/api/projects", json={"title": "提取画风测试"}).raise_for_status().json()["project"]
        client.put(f"/api/projects/{proj['id']}", json={
            "updated": proj["updated"],
            "working_text": "一段关于江南山水画与古籍装帧的完整讲解正文，用于测试提取画面时的画风提示。",
        }).raise_for_status()
        captured_prompts = []

        async def fake_llm(_api, sys_prompt, _user_text, _scope, **_):
            captured_prompts.append(sys_prompt)
            return '{"scene":"青绿山峦与古籍长卷在清晨柔光中展开"}'

        with (
            patch.object(server, "_get_project_llm_profile", return_value={"id": "fixture", "provider": "openai", "model": "gpt"}),
            patch.object(server.API, "__init__", return_value=None),
            patch.object(server.API, "llm", fake_llm),
        ):
            res = task_result(client, client.post(
                f"/api/projects/{proj['id']}/cover/extract",
                json={"style_key": "demo_blue_green_landscape", "main_title": "青绿之间", "visual_only": True},
            ))
        assert res["visual_prompt"]
        assert "封面画风：青绿写意" in captured_prompts[0]


if __name__ == "__main__":
    main()
    test_integrated_cover_styles_and_no_text()
    test_cover_style_ordering_and_extract_style()
    test_cover_style_deletion()
