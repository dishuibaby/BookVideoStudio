"""One-time import of the previous build's local data.

This build keeps the original project format and profile layout, so the first
launch copies projects, settings and API keys from whichever older data
directory exists.  The copy only happens while this build has no database yet
and nothing in the old directory is modified.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
from pathlib import Path

# Older builds that may have local data worth carrying over, newest first.
LEGACY_APP_IDS = ("bookvideo-studio", "moying-studio", "hu-buddy4")
MARKER = "legacy-import.json"
COPY_DIRS = ("projects", "library", "styles")


def legacy_root(target: Path | None = None) -> Path | None:
    """Return the old data directory, or None when it must not be imported."""
    if os.environ.get("HU_BUDDY_DATA_DIR"):
        # An explicit data directory belongs to a test or a portable run.
        return None
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    base = Path(local)
    for app_id in LEGACY_APP_IDS:
        candidate = base / app_id
        if target is not None:
            try:
                if candidate.resolve() == target.resolve():
                    continue
            except OSError:
                pass
        if (candidate / "state.sqlite3").exists():
            return candidate
    return None


def import_legacy_data(target: Path) -> dict | None:
    """Copy the old database, projects and credentials once. Returns a report."""
    if (target / "state.sqlite3").exists():
        return None
    source = legacy_root(target)
    if source is None or not (source / "state.sqlite3").exists():
        return None
    target.mkdir(parents=True, exist_ok=True)
    database = target / "state.sqlite3"
    if database.exists():
        return None
    if not _copy_database(source / "state.sqlite3", database):
        return None

    report: dict = {"source": str(source), "directories": [], "secrets": 0}
    for name in COPY_DIRS:
        folder = source / name
        if folder.is_dir():
            shutil.copytree(folder, target / name, dirs_exist_ok=True)
            report["directories"].append(name)
    report["secrets"] = _copy_secrets(database)
    try:
        (target / MARKER).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass
    return report


def _copy_database(source: Path, target: Path) -> bool:
    """Back up a database, tolerating WAL journals and a read-only source.

    SQLite replays a WAL journal when the file is opened read-write; the old app
    is closed at this point, so that is the cheap path.  If the directory is not
    writable, the trio of database files is copied into a staging folder and the
    copy is opened instead, so a locked source never blocks the import and the
    original files are only ever read.
    """
    try:
        with sqlite3.connect(source) as src:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
        return True
    except (OSError, sqlite3.Error):
        target.unlink(missing_ok=True)
    return _copy_database_via_staging(source, target)


def _copy_database_via_staging(source: Path, target: Path) -> bool:
    staging = target.parent / ".legacy-staging"
    try:
        _remove_staging(staging)
        staging.mkdir(parents=True, exist_ok=True)
        staged = staging / "legacy.sqlite3"
        for suffix in ("", "-wal", "-shm"):
            item = source.with_name(source.name + suffix) if suffix else source
            if item.exists():
                shutil.copy2(item, staged.with_name(staged.name + suffix))
        if not staged.exists():
            return False
        with sqlite3.connect(staged) as src:
            with sqlite3.connect(target) as dst:
                src.backup(dst)
        return True
    except (OSError, sqlite3.Error):
        target.unlink(missing_ok=True)
        return False
    finally:
        _remove_staging(staging)


def _remove_staging(staging: Path) -> None:
    """Remove the staging copy; Windows may hold the journal briefly."""
    import gc
    import time

    for _ in range(5):
        gc.collect()
        shutil.rmtree(staging, ignore_errors=True)
        if not staging.exists():
            return
        time.sleep(0.08)


def _copy_secrets(database: Path) -> int:
    """Copy the stored API keys from an older keyring service to the new one."""
    references: set[str] = set()
    try:
        with sqlite3.connect(database) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='profiles'").fetchone()
        if not row:
            return 0
        for profile in json.loads(row[0]):
            reference = str(profile.get("secret_ref") or "")
            if reference:
                references.add(reference)
    except (sqlite3.Error, ValueError, TypeError):
        return 0
    if not references:
        return 0

    from . import APP_ID
    from .core import Secrets

    try:
        vault = Secrets._vault()
    except Exception:
        return 0
    copied = 0
    for reference in references:
        value = None
        for service in LEGACY_APP_IDS:
            try:
                value = vault.get_password(service, reference)
            except Exception:
                value = None
            if value:
                break
        if not value:
            continue
        try:
            vault.set_password(APP_ID, reference, value)
            copied += 1
        except Exception:
            pass
    return copied