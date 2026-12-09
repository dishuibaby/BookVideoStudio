"""Local Codex CLI image-generation adapter (reuses local codex login session)."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from typing import Any, Callable

from PIL import Image

from .core import uid

CODEX_PROFILE_ID = "image-codex-cli"
_NO_WINDOW_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
CODEX_BASE_URL = "http://127.0.0.1/codex-cli"
CODEX_MODEL = "codex-image"
CODEX_PROFILE = {
    "id": CODEX_PROFILE_ID,
    "kind": "image",
    "provider": "codex-cli",
    "name": "Codex CLI 生图（本机登录态）",
    "base_url": CODEX_BASE_URL,
    "model": CODEX_MODEL,
    "secret_ref": "",
    "proxy_mode": "direct",
}

IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
_CODEX_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "image_path": {"type": "string"},
        "note": {"type": "string"},
    },
    "required": ["image_path", "note"],
    "additionalProperties": False,
}
_CODEX_SEMAPHORE: asyncio.Semaphore | None = None


def codex_semaphore() -> asyncio.Semaphore:
    global _CODEX_SEMAPHORE
    if _CODEX_SEMAPHORE is None:
        _CODEX_SEMAPHORE = asyncio.Semaphore(1)
    return _CODEX_SEMAPHORE


def find_codex_executable() -> str:
    for name in ("codex.cmd", "codex"):
        found = shutil.which(name)
        if found:
            return found
    appdata = os.environ.get("APPDATA", "")
    if appdata:
        candidate = Path(appdata) / "npm" / "codex.cmd"
        if candidate.is_file():
            return str(candidate)
    return ""


def check_codex_available(executable_override: str | None = None) -> str:
    exe = executable_override or find_codex_executable()
    if not exe:
        raise ValueError("未检测到本机 codex CLI，请先安装并登录 codex")
    proc = subprocess.run(
        [exe, "--version"],
        capture_output=True,
        text=True,
        timeout=10,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW_FLAGS,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        raise ValueError(f"codex CLI 不可用：{err or f'exit {proc.returncode}'}")
    return (proc.stdout or "").strip() or "codex-cli"


def build_codex_image_prompt(
    prompt: str,
    negative: str,
    ratio: str,
    resolution: str,
    output_file: Path,
) -> str:
    lines = [
        "请使用你的图像生成能力生成 1 张图片，并把最终图片文件保存到当前工作目录下的 output.png：",
        f"- 目标文件：{output_file.name}",
        f"- 画面比例：{ratio}（清晰度档位：{resolution}）",
        f"- 画面描述：{prompt.strip()}",
    ]
    if negative and negative.strip():
        lines.append(f"- 需要避免的元素：{negative.strip()}")
    lines.append('完成后仅按 JSON Schema 返回 {"image_path": "output.png", "note": "done"}。')
    return "\n".join(lines)


def _snapshot_images(folder: Path) -> dict[Path, int]:
    if not folder.is_dir():
        return {}
    snap: dict[Path, int] = {}
    for entry in folder.iterdir():
        if entry.is_file() and entry.suffix.lower() in IMAGE_EXTENSIONS:
            try:
                snap[entry.resolve()] = entry.stat().st_mtime_ns
            except OSError:
                continue
    return snap


def _find_new_image(folder: Path, before: dict[Path, int]) -> Path | None:
    if not folder.is_dir():
        return None
    newest: tuple[int, Path] | None = None
    for entry in folder.iterdir():
        if not entry.is_file() or entry.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        try:
            resolved = entry.resolve()
            mtime = entry.stat().st_mtime_ns
        except OSError:
            continue
        if resolved not in before or mtime > before[resolved]:
            if newest is None or mtime > newest[0]:
                newest = (mtime, resolved)
    return newest[1] if newest else None


async def _terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if os.name == "nt" and proc.pid:
        try:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                creationflags=_NO_WINDOW_FLAGS,
            )
            return
        except Exception:
            pass
    try:
        proc.kill()
    except ProcessLookupError:
        pass


def _extract_codex_error(stdout_bytes: bytes, stderr_bytes: bytes) -> str:
    """Extract the most actionable error message from Codex CLI JSONL/stderr output."""
    stdout_text = stdout_bytes.decode("utf-8", errors="replace")
    turn_failed_msg = ""
    top_error_msg = ""
    for raw_line in stdout_text.splitlines():
        line = raw_line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        etype = event.get("type")
        if etype == "turn.failed":
            err = event.get("error")
            if isinstance(err, dict) and err.get("message"):
                turn_failed_msg = str(err["message"])
        elif etype == "error" and event.get("message"):
            top_error_msg = str(event["message"])

    if turn_failed_msg or top_error_msg:
        return str(turn_failed_msg or top_error_msg).strip()[:600]

    raw_text = (stderr_bytes or stdout_bytes).decode("utf-8", errors="replace")
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    if not lines:
        return ""
    error_lines = [ln for ln in lines if ln.lower().startswith("error:")]
    if error_lines:
        return "\n".join(error_lines)[-600:]
    filtered = [
        ln for ln in lines
        if not ln.lower().startswith("warning:") and "WARN codex_mcp_startup" not in ln
    ]
    chosen = filtered if filtered else lines
    return "\n".join(chosen)[-600:]


def _resolve_generated_file(
    job_dir: Path,
    expected_out: Path,
    result_path: Path,
    generated_dir: Path,
    before_generated: dict[Path, int],
) -> Path | None:
    if expected_out.is_file() and expected_out.stat().st_size > 0:
        return expected_out

    if result_path.is_file():
        try:
            parsed = json.loads(result_path.read_text(encoding="utf-8", errors="replace"))
            raw_path = str(parsed.get("image_path") or "").strip() if isinstance(parsed, dict) else ""
            if raw_path:
                cand = Path(raw_path)
                if not cand.is_absolute():
                    cand = job_dir / cand
                resolved = cand.resolve()
                allowed_roots = (job_dir.resolve(), generated_dir.resolve())
                if any(resolved.is_relative_to(root) for root in allowed_roots) and resolved.is_file() and resolved.stat().st_size > 0:
                    return resolved
        except (ValueError, OSError):
            pass

    for folder in (job_dir, generated_dir):
        found = _find_new_image(folder, {} if folder == job_dir else before_generated)
        if found and found.stat().st_size > 0:
            return found
    return None


async def generate_codex_image(
    prompt: str,
    negative: str,
    ratio: str,
    resolution: str,
    directory: str | Path,
    token: Any,
    progress: Callable[[str], None] = lambda _: None,
    *,
    reference: str = "",
    timeout_sec: int = 180,
    executable_override: str | None = None,
    generated_dir_override: Path | None = None,
) -> bytes:
    """Invoke `codex exec` in an isolated temp job directory and return PNG bytes."""
    exe = executable_override or find_codex_executable()
    if not exe:
        raise ValueError("未检测到本机 codex CLI，请先安装并登录 codex")

    base_dir = Path(directory)
    base_dir.mkdir(parents=True, exist_ok=True)
    job_dir = base_dir / f".codex-job-{uid()}"
    job_dir.mkdir(parents=True, exist_ok=True)
    schema_path = job_dir / "schema.json"
    result_path = job_dir / "result.json"
    expected_out = job_dir / "output.png"
    generated_dir = generated_dir_override or (Path.home() / ".codex" / "generated_images")
    before_generated = _snapshot_images(generated_dir)

    try:
        schema_path.write_text(json.dumps(_CODEX_OUTPUT_SCHEMA), encoding="utf-8")
        full_prompt = build_codex_image_prompt(prompt, negative, ratio, resolution, expected_out)
        cmd = [
            exe,
            "exec",
            "--ephemeral",
            "--skip-git-repo-check",
            "--sandbox",
            "workspace-write",
            "-c",
            "approval_policy=never",
            "-C",
            str(job_dir),
            "--json",
            "--output-schema",
            str(schema_path),
            "-o",
            str(result_path),
        ]
        if reference and Path(reference).is_file():
            cmd.extend(["-i", str(Path(reference).resolve())])
        cmd.append("-")

        progress("正在启动本机 Codex CLI 生图…")
        async with codex_semaphore():
            token.check()
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=_NO_WINDOW_FLAGS,
            )
            if proc.stdin:
                proc.stdin.write(full_prompt.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()

            deadline = time.monotonic() + timeout_sec
            while proc.returncode is None:
                try:
                    token.check()
                except Exception:
                    await _terminate_process_tree(proc)
                    raise
                if time.monotonic() > deadline:
                    await _terminate_process_tree(proc)
                    raise ValueError(f"Codex CLI 生图超时（超过 {timeout_sec} 秒）")
                try:
                    await asyncio.wait_for(proc.wait(), timeout=0.3)
                except asyncio.TimeoutError:
                    continue

            stdout_bytes = await proc.stdout.read() if proc.stdout else b""
            stderr_bytes = await proc.stderr.read() if proc.stderr else b""
            if proc.returncode != 0:
                err_msg = _extract_codex_error(stdout_bytes, stderr_bytes)
                raise ValueError(f"Codex CLI 生图失败（exit {proc.returncode}）：{err_msg or '请检查 codex 登录态或配额'}")

        found = _resolve_generated_file(job_dir, expected_out, result_path, generated_dir, before_generated)
        if not found:
            raise ValueError("Codex CLI 执行完成但未产出图片文件，请确认当前账号已开启生图能力")

        with Image.open(found) as im:
            im.verify()
        return found.read_bytes()
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
