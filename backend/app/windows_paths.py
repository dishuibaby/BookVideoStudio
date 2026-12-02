from __future__ import annotations

import errno
import os
import stat
from pathlib import Path


_WINDOWS = os.name == "nt"
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_NAME_SURROGATE_TAGS = {
    0xA0000003,  # IO_REPARSE_TAG_MOUNT_POINT (junction / mounted volume)
    0xA000000C,  # IO_REPARSE_TAG_SYMLINK
}


def _absolute(path: str | os.PathLike[str]) -> Path:
    """Return a lexical absolute path without following filesystem links."""
    return Path(os.path.abspath(os.path.expanduser(os.fspath(path))))


def _strip_extended_prefix(path: str) -> str:
    """Convert Win32 extended drive/UNC paths to ordinary absolute paths."""
    folded = path.casefold()
    if folded.startswith("\\\\?\\unc\\"):
        return "\\\\" + path[8:]
    if folded.startswith("\\\\?\\"):
        return path[4:]
    return path


def _is_name_surrogate(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    if not attributes & _REPARSE_POINT:
        return False
    tag = getattr(info, "st_reparse_tag", 0)
    return tag in _NAME_SURROGATE_TAGS


def normalize_windows_path(
    path: str | os.PathLike[str], *, max_links: int = 40
) -> Path:
    """Return an absolute path with Windows junctions/symlinks expanded.

    ``Path.resolve()`` follows a junction in one filesystem operation.  A process
    running with Windows RedirectionGuard can reject that operation with WinError
    448 when the junction was created without elevation.  ``lstat`` and
    ``readlink`` inspect the reparse point itself, so resolving one component at a
    time also works in that process mode.

    Missing tail components are preserved, allowing callers to normalize an
    output path before creating it.  Cycles and excessive link chains raise
    ``OSError(ELOOP)`` instead of looping forever.
    """
    if isinstance(max_links, bool) or not isinstance(max_links, int) or max_links < 1:
        raise ValueError("max_links must be a positive integer")

    pending = _absolute(path)
    if not _WINDOWS:
        return pending

    seen: set[str] = set()
    followed = 0
    while True:
        pending = _absolute(pending)
        parts = pending.parts
        current = Path(pending.anchor)
        replaced = False

        for index, part in enumerate(parts[1:], start=1):
            candidate = current / part
            try:
                info = os.lstat(candidate)
            except FileNotFoundError:
                return candidate.joinpath(*parts[index + 1 :])

            if not _is_name_surrogate(info):
                current = candidate
                continue

            key = os.path.normcase(os.path.normpath(os.fspath(candidate)))
            if key in seen:
                raise OSError(errno.ELOOP, "filesystem link cycle detected", candidate)
            if followed >= max_links:
                raise OSError(errno.ELOOP, "too many filesystem links", candidate)
            seen.add(key)
            followed += 1

            target = Path(_strip_extended_prefix(os.readlink(candidate)))
            if not target.is_absolute():
                target = candidate.parent / target
            pending = target.joinpath(*parts[index + 1 :])
            replaced = True
            break

        if not replaced:
            return current
