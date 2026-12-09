from __future__ import annotations
import ctypes
from ctypes import wintypes
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

WORK_DIR = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
PYTHON_EXE = Path.home() / "AppData/Local/Programs/Python/Python313/python.exe"
BACKEND_SCRIPT = WORK_DIR / "backend" / "start_backend.py"
HEALTH_URL = "http://127.0.0.1:8765/api/health"
APP_URL = "http://127.0.0.1:8765/"


def backend_healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as resp:
            info = json.load(resp)
            return info.get("ok") is True and info.get("application") == "bingvbox-studio"
    except (OSError, ValueError, AttributeError):
        return False


def resolve_backend_python():
    configured = os.environ.get("BINGVBOX_PYTHON")
    candidates = [WORK_DIR / ".venv" / "Scripts" / "python.exe", PYTHON_EXE]
    if configured:
        candidates.insert(0, Path(configured))
    return next((str(path) for path in candidates if path.is_file()), None) or shutil.which("python")


def ensure_backend():
    if backend_healthy():
        return
    if not BACKEND_SCRIPT.is_file():
        raise RuntimeError("找不到工作台后端文件。请把启动器放在项目目录。")
    py = resolve_backend_python()
    if not py:
        raise RuntimeError("找不到本机 Python，无法启动工作台。")
    log_dir = WORK_DIR / "tmp"
    log_dir.mkdir(parents=True, exist_ok=True)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    with (log_dir / "backend_stdout.log").open("ab") as out_f, (log_dir / "backend_stderr.log").open("ab") as err_f:
        process = subprocess.Popen(
            [py, "-B", str(BACKEND_SCRIPT)], cwd=WORK_DIR, stdout=out_f, stderr=err_f,
            stdin=subprocess.DEVNULL, creationflags=creationflags, close_fds=True,
        )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if backend_healthy():
            return
        if process.poll() is not None:
            break
        time.sleep(0.35)
    raise RuntimeError(f"工作台未能启动。请检查 8765 端口和日志：\n{log_dir / 'backend_stderr.log'}")


def _work_area_rect() -> tuple[int, int, int, int]:
    try:
        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            w = max(800, rect.right - rect.left)
            h = max(600, rect.bottom - rect.top)
            return rect.left, rect.top, w, h
    except Exception:
        pass
    try:
        w = max(800, ctypes.windll.user32.GetSystemMetrics(0))
        h = max(600, ctypes.windll.user32.GetSystemMetrics(1))
        return 0, 0, w, h
    except Exception:
        return 0, 0, 1920, 1080


def _default_window_geometry() -> tuple[int, int, int, int, bool]:
    left, top, work_w, work_h = _work_area_rect()
    win_w = min(1800, work_w)
    win_h = work_h if work_w <= 1800 else min(1100, work_h)
    pos_x = left + max(0, (work_w - win_w) // 2)
    pos_y = top + max(0, (work_h - win_h) // 2)
    return pos_x, pos_y, win_w, win_h, work_w <= 1800


def desktop_app_url():
    try:
        modified = (WORK_DIR / "frontend" / "dist" / "index.html").stat().st_mtime_ns
    except OSError:
        return APP_URL
    return f"{APP_URL}?build={modified}"


def open_desktop_window():
    url = desktop_app_url()
    edge_candidates = [
        shutil.which("msedge.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge = next((p for p in edge_candidates if p and Path(p).is_file()), None)
    if edge:
        pos_x, pos_y, win_w, win_h, maximize = _default_window_geometry()
        args = [edge, f"--app={url}", f"--window-position={pos_x},{pos_y}", f"--window-size={win_w},{win_h}"]
        if maximize:
            args.append("--start-maximized")
        subprocess.Popen(args, close_fds=True)
    else:
        webbrowser.open(url)


def main():
    check_only = "--check" in sys.argv[1:]
    try:
        ensure_backend()
        if not check_only:
            open_desktop_window()
    except (RuntimeError, OSError) as exc:
        if not check_only:
            ctypes.windll.user32.MessageBoxW(None, str(exc), "BingVBox Studio", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
