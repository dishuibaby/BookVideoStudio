from __future__ import annotations
import ctypes
import json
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


def ensure_backend():
    if backend_healthy():
        return
    if not BACKEND_SCRIPT.is_file():
        raise RuntimeError("找不到工作台后端文件。请把启动器放在项目目录。")
    py = str(PYTHON_EXE) if PYTHON_EXE.is_file() else shutil.which("python")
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


def open_desktop_window():
    edge_candidates = [
        shutil.which("msedge.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge = next((p for p in edge_candidates if p and Path(p).is_file()), None)
    if edge:
        subprocess.Popen([edge, f"--app={APP_URL}", "--window-size=1180,780"], close_fds=True)
    else:
        webbrowser.open(APP_URL)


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
