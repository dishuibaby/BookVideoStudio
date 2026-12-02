from __future__ import annotations

import json
import os
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from uuid import uuid4


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}-{uuid4().hex}")
    with temporary.open("x", encoding="utf-8") as output:
        json.dump(value, output, ensure_ascii=False, indent=2)
        output.flush()
        os.fsync(output.fileno())
    temporary.replace(path)


def _read_config(config):
    if not config.exists():
        return {}
    value = json.loads(config.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("工作台数据目录配置不正确")
    return value


def storage_lease(config):
    """Keep one live writer for the configured database until the process exits."""
    config.parent.mkdir(parents=True, exist_ok=True)
    lock = config.with_suffix(".lock").open("a+b")
    try:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        return lock
    except OSError:
        lock.close()
        raise


def absolute_directory(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请填写完整的本地目录")
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError("请填写完整的本地目录")
    path = path.resolve()
    if path.exists() and not path.is_dir():
        raise ValueError("选中的路径不是目录")
    return path


def _destination(value, source, config):
    dest = absolute_directory(value)
    if dest.is_relative_to(source) or source.is_relative_to(dest) or config.is_relative_to(dest):
        raise ValueError("新目录须与当前目录分开")
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("请选择空目录，或填写尚未创建的新目录")
    return dest


def storage_status(config, current, override=False):
    state = {} if override else _read_config(config)
    return {"current": str(current), "pending": state.get("pending", ""),
            "error": state.get("error", ""), "selectable": not override}


def schedule_migration(config, source, value):
    requested = absolute_directory(value)
    pending = "" if requested == source else str(_destination(value, source, config))
    _write_json(config, {"current": str(source), "pending": pending})
    return storage_status(config, source)


def _moved_path(value, source, dest):
    if value.startswith("/api/media?"):
        query = parse_qs(urlsplit(value).query)
        if paths := query.get("path"):
            moved = _moved_path(paths[0], source, dest)
            return "/api/media?path=" + quote(moved, safe="") if moved != paths[0] else value
    normalized = value.replace(chr(92), "/")
    prefix = source.as_posix().rstrip("/")
    match, base = normalized, prefix
    if os.name == "nt":
        match, base = match.casefold(), base.casefold()
    if match == base:
        return dest.as_posix()
    if match.startswith(base + "/"):
        return dest.as_posix() + normalized[len(prefix):]
    return value


def _rebase(value, source, dest):
    if isinstance(value, dict):
        return {key: _rebase(item, source, dest) for key, item in value.items()}
    if isinstance(value, list):
        return [_rebase(item, source, dest) for item in value]
    return _moved_path(value, source, dest) if isinstance(value, str) else value


def _rebase_project(value, source, dest):
    moved = _rebase(value, source, dest)
    if not isinstance(value, dict) or not isinstance(value.get("shots"), list):
        return moved
    for old, new in zip(value["shots"], moved["shots"]):
        if not isinstance(old, dict) or old.get("reference") == new.get("reference"):
            continue
        for entry in new.get("image_history") or []:
            if isinstance(entry, dict):
                alias = entry.get("studio_moved_reference") or {}
                previous = alias.get("previous", []) if alias.get("current") == new["reference"] else []
                entry["studio_moved_reference"] = {
                    "current": new["reference"], "previous": [*previous, old["reference"]],
                }
    return moved


DB_PATH_FIELDS = {
    "projects": ("data",), "settings": ("value",), "attempts": ("data",),
    "lab": ("path", "data"), "lab_jobs": ("path", "data"),
    "production_jobs": ("snapshot", "metadata"), "production_events": ("data",),
}


def _rewrite_db(db, source, dest):
    with db:
        for table, fields in DB_PATH_FIELDS.items():
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            for field in fields:
                if field not in columns:
                    continue
                rows = db.execute(f"SELECT rowid, {field} FROM {table}").fetchall()
                for rowid, text in rows:
                    if not isinstance(text, str):
                        continue
                    try:
                        value = json.loads(text)
                    except ValueError:
                        replacement = _moved_path(text, source, dest)
                    else:
                        transform = _rebase_project if table == "projects" else _rebase
                        moved = transform(value, source, dest)
                        replacement = json.dumps(moved, ensure_ascii=False) if moved != value else text
                    if replacement != text:
                        db.execute(f"UPDATE {table} SET {field}=? WHERE rowid=?", (replacement, rowid))
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("新数据库校验失败")


def _copy_storage(source, dest):
    db_path = source / "state.sqlite3"
    if not db_path.is_file():
        raise ValueError("找不到当前工作台数据库")
    for folder, directories, files in os.walk(source, followlinks=False):
        for name in (*directories, *files):
            path = Path(folder) / name
            if path.is_symlink() or os.path.isjunction(path):
                raise ValueError(f"数据目录含链接，请先单独确认其目标：{path}")
    dest.mkdir(parents=True, exist_ok=True)
    db_files = {"state.sqlite3", "state.sqlite3-wal", "state.sqlite3-shm", "state.sqlite3-journal"}
    def ignore(folder, names):
        return db_files.intersection(names) if Path(folder) == source else ()
    shutil.copytree(source, dest, dirs_exist_ok=True, ignore=ignore)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as old, \
         closing(sqlite3.connect(dest / "state.sqlite3")) as new:
        old.backup(new)
        _rewrite_db(new, source, dest)
    for path in dest.rglob("*.json"):
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError):
            continue
        transform = _rebase_project if path.name == "project.json" else _rebase
        moved = transform(value, source, dest)
        if moved != value:
            _write_json(path, moved)


def startup_data_directory(config, default):
    state = _read_config(config)
    source = Path(state.get("current") or default).resolve()
    pending = state.get("pending")
    if not pending:
        return source
    try:
        destination = _destination(pending, source, config)
        _copy_storage(source, destination)
        _write_json(config, {"current": str(destination)})
        return destination
    except (OSError, ValueError, sqlite3.Error) as exc:
        _write_json(config, {"current": str(source), "error": f"未切换数据目录：{exc}"})
        return source
