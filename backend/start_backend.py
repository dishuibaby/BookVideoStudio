from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import core_bridge  # noqa: E402,F401  (initializes sys.path for BingVBox & venv)
import uvicorn  # noqa: E402


def main() -> None:
    from server import app

    listener = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="info"))
    restart_requested = False

    def restart_backend():
        nonlocal restart_requested
        restart_requested = True
        listener.should_exit = True

    app.state.restart_backend = restart_backend
    listener.run()
    if restart_requested:
        flags = 0
        if os.name == "nt":
            flags = (
                getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                | getattr(subprocess, "DETACHED_PROCESS", 0)
            )
        subprocess.Popen(
            [sys.executable, "-B", str(Path(__file__).resolve())],
            cwd=BACKEND_DIR.parent,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )


if __name__ == "__main__":
    main()
