"""Tests for Codex CLI image provider integration."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

workspace = Path(__file__).resolve().parent.parent
(workspace / "tmp").mkdir(exist_ok=True)
root = Path(tempfile.mkdtemp(prefix="codex-image-test-", dir=workspace / "tmp"))
os.environ["BINGVBOX_STUDIO_DATA_DIR"] = str(root / "data")
sys.path.insert(0, str(workspace / "backend"))

import server
from app.codex_image import CODEX_PROFILE_ID, _extract_codex_error, generate_codex_image
from app.jobs import CancelToken, Cancelled


def _make_fake_codex_script(target_mode: str, generated_dir: Path) -> Path:
    script = root / f"fake_codex_{target_mode}.py"
    png_path = generated_dir / "codex_fallback.png"
    script.write_text(
        f"""import json, sys, time
from pathlib import Path
from PIL import Image

args = sys.argv[1:]
if args == ["--version"]:
    print("codex-cli 0.174.0-test")
    sys.exit(0)

job_dir = Path(args[args.index("-C") + 1])
out_json = Path(args[args.index("-o") + 1])
_prompt = sys.stdin.read()

if "{target_mode}" == "sleep":
    time.sleep(5)
    sys.exit(0)

if "{target_mode}" == "direct":
    if "-c" not in args or "approval_policy=never" not in args:
        sys.stderr.write("missing -c approval_policy=never\\n")
        sys.exit(2)
    img = Image.new("RGB", (64, 64), (40, 120, 200))
    img.save(job_dir / "output.png")
    out_json.write_text(json.dumps({{"image_path": "output.png", "note": "done"}}), encoding="utf-8")
elif "{target_mode}" == "fallback":
    Path({str(generated_dir)!r}).mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (64, 64), (200, 90, 50))
    img.save({str(png_path)!r})
    out_json.write_text(json.dumps({{"image_path": "", "note": "saved to generated_images"}}), encoding="utf-8")
""",
        encoding="utf-8",
    )
    wrapper = root / f"fake_codex_{target_mode}.cmd"
    wrapper.write_text(f'@echo off\r\nchcp 65001 >nul\r\n"{sys.executable}" "{script}" %*\r\n', encoding="utf-8")
    return wrapper


def test_providers_endpoint_exposes_codex_profile():
    with TestClient(server.app, base_url="http://127.0.0.1") as client:
        client.post("/api/session", headers={"X-Studio-Client": "workbench"}).raise_for_status()
        with patch("core_bridge.find_codex_executable", return_value="C:/fake/codex.cmd"):
            providers = client.get("/api/providers").raise_for_status().json()["providers"]
        codex_rows = [p for p in providers if p["id"] == CODEX_PROFILE_ID]
        assert len(codex_rows) == 1
        assert codex_rows[0]["provider"] == "codex-cli"
        assert codex_rows[0]["has_key"] is True
        assert "image" in codex_rows[0]["kinds"]


def test_generate_codex_image_direct_and_fallback():
    gen_dir = root / "generated_images"
    work_dir = root / "work"
    direct_exe = _make_fake_codex_script("direct", gen_dir)
    fallback_exe = _make_fake_codex_script("fallback", gen_dir)

    raw_direct = asyncio.run(
        generate_codex_image(
            "夕阳下的书桌", "", "9:16", "1K", work_dir, CancelToken(),
            executable_override=str(direct_exe), generated_dir_override=gen_dir,
        )
    )
    assert raw_direct[:8] == b"\x89PNG\r\n\x1a\n"
    assert not any(p.name.startswith(".codex-job-") for p in work_dir.iterdir())

    raw_fallback = asyncio.run(
        generate_codex_image(
            "古风庭院", "", "16:9", "2K", work_dir, CancelToken(),
            executable_override=str(fallback_exe), generated_dir_override=gen_dir,
        )
    )
    assert raw_fallback[:8] == b"\x89PNG\r\n\x1a\n"
    assert not any(p.name.startswith(".codex-job-") for p in work_dir.iterdir())


def test_generate_codex_image_cancel():
    gen_dir = root / "generated_images"
    work_dir = root / "work_cancel"
    sleep_exe = _make_fake_codex_script("sleep", gen_dir)
    token = CancelToken()

    async def run_and_cancel():
        task = asyncio.create_task(
            generate_codex_image(
                "测试取消", "", "9:16", "1K", work_dir, token,
                executable_override=str(sleep_exe), generated_dir_override=gen_dir,
            )
        )
        await asyncio.sleep(0.25)
        token.event.set()
        await task

    try:
        asyncio.run(run_and_cancel())
        raise AssertionError("Expected Cancelled")
    except Cancelled:
        pass
    assert not any(p.name.startswith(".codex-job-") for p in work_dir.iterdir())


def test_extract_codex_error_prefers_json_error_over_mcp_warn():
    stdout = "\n".join([
        '{"type":"item.completed","item":{"id":"item_0","type":"error","message":"deprecated feature"}}',
        '{"type":"error","message":"You\'ve hit your usage limit"}',
        '{"type":"turn.failed","error":{"message":"You\'ve hit your usage limit"}}',
    ]).encode("utf-8")
    stderr = b'2026-12-09T03:44:28Z WARN codex_mcp_startup: MCP server unavailable server_name="scys-mcp"'
    assert _extract_codex_error(stdout, stderr) == "You've hit your usage limit"
