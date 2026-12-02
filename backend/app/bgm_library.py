from __future__ import annotations

import hashlib
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


SUPPORTED_BGM_EXTENSIONS = frozenset(
    {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav", ".wma"}
)
REFERENCE_BGM_NAME = "对标草稿背景音乐"
REFERENCE_BGM_FILENAME = "default-bgm.mp3"

_UNSAFE_WINDOWS_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


class _StoreLike(Protocol):
    root: Path


@dataclass(frozen=True, slots=True)
class BGMEntry:
    """One local background-music file available to projects."""

    name: str
    filename: str
    path: Path
    size: int


def bundled_reference_bgm(resource_root: str | Path | None = None) -> Path | None:
    """Return the packaged reference BGM without changing user data.

    ``resource_root`` accepts either the application root or the resources
    directory itself.  PyInstaller exposes the application root through
    ``sys._MEIPASS``; the same layout is used while running from source.
    """

    root = Path(resource_root) if resource_root is not None else Path(
        getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)
    )
    candidates = (
        root / REFERENCE_BGM_FILENAME,
        root / "resources" / REFERENCE_BGM_FILENAME,
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def resolve_project_bgm(project, resource_root: str | Path | None = None) -> Path | None:
    """Resolve a project's BGM mode while preserving explicit old choices.

    Old UI versions only wrote ``project.bgm``.  A real file therefore wins
    for every enabled mode.  ``none`` is the only value that explicitly turns
    music off; an empty ``auto_reference`` project uses the packaged track.
    """

    mode = str(getattr(project, "bgm_mode", "custom") or "custom")
    if mode == "none":
        return None
    selected = Path(str(getattr(project, "bgm", "") or ""))
    if selected.is_file():
        return selected.resolve()
    if mode == "auto_reference":
        return bundled_reference_bgm(resource_root)
    return None


def _file_digest(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def safe_bgm_name(value: str) -> str:
    """Return a portable filename stem while keeping readable Unicode names."""

    name = unicodedata.normalize("NFKC", str(value))
    name = _UNSAFE_WINDOWS_CHARS.sub(" ", name)
    name = " ".join(name.split()).strip(" .")
    if not name:
        name = "背景音乐"
    if name.split(".", 1)[0].upper() in _WINDOWS_RESERVED_NAMES:
        name = f"_{name}"
    # Leave room for a collision suffix and the audio extension under the
    # Windows 255-character component limit.
    return name[:180].rstrip(" .") or "背景音乐"


class BGMLibrary:
    """A file-based, user-local BGM library rooted below ``Store.root``."""

    def __init__(self, store: _StoreLike, resource_root: str | Path | None = None):
        self.root = Path(store.root) / "library" / "bgm"
        self.resource_root = Path(resource_root) if resource_root is not None else None
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _entry(path: Path) -> BGMEntry:
        return BGMEntry(
            name=path.stem,
            filename=path.name,
            path=path,
            size=path.stat().st_size,
        )

    def list_entries(self) -> list[BGMEntry]:
        """List supported audio files in deterministic display order."""

        entries = [
            self._entry(path)
            for path in self.root.iterdir()
            if path.is_file() and path.suffix.lower() in SUPPORTED_BGM_EXTENSIONS
        ]
        return sorted(entries, key=lambda entry: (entry.name.casefold(), entry.filename.casefold()))

    def ensure_reference_entry(self) -> BGMEntry | None:
        """Materialize the packaged BGM in the local library when available.

        Importing is content-addressed by :meth:`import_file`, so repeated app
        starts neither overwrite user files nor create duplicate copies.
        """

        packaged = bundled_reference_bgm(self.resource_root)
        if packaged is None:
            return None
        return self.import_file(packaged, REFERENCE_BGM_NAME)

    def import_file(self, source: str | Path, name: str | None = None) -> BGMEntry:
        """Copy an audio file into the library without replacing existing data.

        Files with identical content reuse the existing entry even when their
        source filenames differ. A readable numeric suffix is used when a safe
        filename is already occupied by different content.
        """

        source_path = Path(source)
        if not source_path.is_file():
            raise ValueError("背景音乐文件不存在")
        extension = source_path.suffix.lower()
        if extension not in SUPPORTED_BGM_EXTENSIONS:
            supported = " ".join(sorted(SUPPORTED_BGM_EXTENSIONS))
            raise ValueError(f"不支持该背景音乐格式；支持：{supported}")

        source_size = source_path.stat().st_size
        source_digest = _file_digest(source_path)
        for entry in self.list_entries():
            if entry.size != source_size:
                continue
            try:
                if _file_digest(entry.path) == source_digest:
                    return entry
            except OSError:
                # A manually added file may be temporarily locked. It should
                # not stop a different, valid file from being imported.
                continue

        stem = safe_bgm_name(source_path.stem if name is None else name)
        number = 1
        while True:
            suffix = "" if number == 1 else f" ({number})"
            destination = self.root / f"{stem}{suffix}{extension}"
            try:
                # Exclusive creation is deliberate: a concurrent import can
                # never overwrite a track that has just appeared.
                with source_path.open("rb") as input_file, destination.open("xb") as output_file:
                    shutil.copyfileobj(input_file, output_file, length=1024 * 1024)
            except FileExistsError:
                number += 1
                continue
            except Exception:
                destination.unlink(missing_ok=True)
                raise
            return self._entry(destination)
