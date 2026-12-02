"""Where BingVBox keeps its data.

The app is portable first: when the folder holding the executable is writable,
the data lives in a sibling ``data`` folder.  That keeps a copy on a USB stick
or in a user-chosen install folder self-contained, and it survives machines
where security software refuses to create folders under %LOCALAPPDATA%.
"""
from __future__ import annotations

import os
import sys
import uuid
from pathlib import Path

from . import APP_ID

_CACHE: Path | None = None
_KEY: tuple | None = None


def candidates() -> list[Path]:
    """Writable data locations, in order of preference."""
    override = os.environ.get("HU_BUDDY_DATA_DIR")
    if override:
        return [Path(override)]
    home = Path.home()
    executable = Path(getattr(sys, "executable", home))
    try:
        program_dir = executable.resolve().parent
    except OSError:
        program_dir = executable.parent
    places = [program_dir / "data"]
    for variable in ("LOCALAPPDATA", "APPDATA"):
        value = os.environ.get(variable)
        if value:
            places.append(Path(value) / APP_ID)
    places.append(home / APP_ID)
    places.append(home / "Documents" / APP_ID)
    return places


def _writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ("write-probe-" + uuid.uuid4().hex[:8])
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def data_home() -> Path:
    global _CACHE, _KEY
    key = (
        os.environ.get("HU_BUDDY_DATA_DIR"),
        os.environ.get("LOCALAPPDATA"),
        os.environ.get("APPDATA"),
        str(getattr(sys, "executable", "")),
    )
    if _CACHE is None or _KEY != key:
        for candidate in candidates():
            if _writable(candidate):
                _CACHE = candidate
                break
        else:
            _CACHE = candidates()[0]
        _KEY = key
    return _CACHE