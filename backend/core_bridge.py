from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterator
from contextlib import closing, contextmanager, nullcontext
from contextvars import ContextVar
from itertools import chain
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable
from weakref import WeakValueDictionary

BACKEND_DIR = Path(__file__).resolve().parent
BINGVBOX_SRC = Path(os.environ.get("BINGVBOX_RUNTIME_ROOT") or BACKEND_DIR)
_DEFAULT_FALLBACK_VENV = Path(
    r"C:\Users\m1368\Documents\deepseek-harness\default-workspace\hu-buddy-src\.venv\Lib\site-packages"
)
_env_site = os.environ.get("BINGVBOX_RUNTIME_SITE_PACKAGES")
VENV_SITE_PACKAGES = Path(_env_site) if _env_site else _DEFAULT_FALLBACK_VENV
from studio_storage import startup_data_directory, storage_lease
from studio_queue import QueueStore, submission
from studio_copy_store import CopyLibraryStore
from app.codex_image import find_codex_executable

DEFAULT_DATA_DIR = Path.home() / "Documents" / "BingVBox Studio" / "data"
STORAGE_CONFIG = DEFAULT_DATA_DIR.parent / "storage.json"
DATA_DIR_OVERRIDE = os.environ.get("BINGVBOX_STUDIO_DATA_DIR")
_storage_lease = None if DATA_DIR_OVERRIDE else storage_lease(STORAGE_CONFIG)
LIVE_DATA_DIR = Path(DATA_DIR_OVERRIDE).resolve() if DATA_DIR_OVERRIDE else startup_data_directory(STORAGE_CONFIG, DEFAULT_DATA_DIR)


def setup_paths() -> None:
    src_str = str(BINGVBOX_SRC)
    if src_str not in sys.path:
        sys.path.insert(0, src_str)
    site_str = str(VENV_SITE_PACKAGES)
    if VENV_SITE_PACKAGES.is_dir() and site_str not in sys.path:
        sys.path.append(site_str)


setup_paths()

from app.core import Project, Secrets, Store, atomic_json, digest, now, uid  # noqa: E402
from app.jobs import Cancelled, CancelToken as BaseCancelToken  # noqa: E402
from app.prompts import PromptLibrary  # noqa: E402
from app.providers import (  # noqa: E402
    DEFAULT_PROFILES,
    new_selectable_profile,
    profile_for_kind,
    profile_kinds,
    profile_supports_kind,
    retired_profile_reason,
)
from project_validation import ProjectDataError, decode_project_snapshot, parse_project_snapshot, require_valid_project
from studio_copy_library import DOCUMENT_PREFIX, LINKS, META, is_copy_document

logger = logging.getLogger(__name__)
active_task = ContextVar("studio_task", default=None)
Secrets.SERVICE = "BingVBoxStudio"


class ProjectConflict(ValueError):
    def __init__(self):
        super().__init__("项目已在其他操作中更改，请重新打开项目后重试")


class TaskBusy(ValueError):
    pass


def _write_json_with_retry(path: Path, data: dict[str, Any]) -> None:
    for attempt in range(4):
        try:
            atomic_json(path, data)
            return
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(.05 * (attempt + 1))


def preserve_task_candidate(project, shot_id=None) -> bool:
    task = active_task.get()
    if not task or task["project_id"] != project.id:
        return False
    before = copy.deepcopy(getattr(project, "_stored_snapshot", {}))
    candidate = project.snapshot()
    settings = getattr(project, "_pending_studio_settings", {})
    path = store._candidate_file(task["id"])
    try:
        if shot_id:
            # A batch may produce several candidates after its inputs change.
            base_shot = next(row for row in before["shots"] if row["id"] == shot_id)
            new_shot = next(row for row in candidate["shots"] if row["id"] == shot_id)
            if path.is_file():
                previous = json.loads(path.read_text(encoding="utf-8"))
                before, candidate = previous["before"], previous["candidate"]
            else:
                before["shots"] = []
                candidate["shots"] = []
            for data, shot in ((before, base_shot), (candidate, new_shot)):
                data["shots"] = [
                    row for row in data["shots"] if not isinstance(row, dict) or row.get("id") != shot_id
                ] + [shot]
        atomic_json(path, {"before": before, "candidate": candidate, "settings": settings})
    except (OSError, ValueError, TypeError, KeyError, StopIteration):
        logger.exception("Could not retain unadopted result for task %s", task["id"])
        return False
    task["unadopted"] = True
    return True


_COMMENT_TEMPLATE_KEY = "comment_guide_templates"
_COMMENT_TEMPLATE_KEYS = (_COMMENT_TEMPLATE_KEY, "comment_templates")
_COPY_REVIEW_SETTING = "studio_copy_review"
_IMPORT_PENDING_MARKER = ".studio-import-pending"


def _comment_template_list(settings, defaults):
    for key in _COMMENT_TEMPLATE_KEYS:
        stored = settings.get(key)
        if isinstance(stored, list):
            return stored
    return copy.deepcopy(defaults)


def visible_comment_templates(rows: list) -> list[dict[str, Any]]:
    return [
        item for item in rows
        if isinstance(item, dict)
        and all(isinstance(value := item.get(key), str) and value.strip() for key in ("id", "name", "content"))
    ]


_PROMPT_ASSET_SETTINGS = {"prompt": "prompt_overrides", "style": "custom_styles"}


def _prompt_history_key(kind: str, item_id: str) -> str:
    return f"studio_versions:{kind}:{item_id}"


class StudioStore(Store):
    on_materials_saved = None

    def attempt(self, kind, scope, inputs, provider):
        from app.model_costs import snapshot

        current = active_task.get()
        billing = snapshot(self, kind, scope, inputs, provider, current)
        attempt_id = super().attempt(kind, scope, inputs, provider, billing=billing)
        if current and billing and billing["purpose"] == "transcription":
            current.setdefault("transcription_attempts", []).append(attempt_id)
        if current and current.get("durable"):
            current.setdefault("provider_attempts", []).append(attempt_id)
            tasks.queue.save_task(current)
        return attempt_id

    def __init__(self, root):
        super().__init__(root)
        self._mirror_locks_guard = threading.Lock()
        self._mirror_locks = WeakValueDictionary()
        self._pending_mirrors: set[str] = set()
        self.copy_store = CopyLibraryStore(self.connect)

    @property
    def _candidate_dir(self) -> Path:
        return self.root / "studio-candidates"

    def _candidate_file(self, task_id: str) -> Path:
        return self._candidate_dir / f"{task_id}.json"

    def candidate_task_ids(self) -> Iterator[str]:
        return (path.stem for path in self._candidate_dir.glob("*.json"))

    def read_task_candidate(self, task_id: str) -> dict[str, Any]:
        try:
            data = json.loads(self._candidate_file(task_id).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def read_settings(self, *keys: str, connection=None) -> dict[str, Any]:
        if not keys:
            return {}
        placeholders = ", ".join("?" for _ in keys)
        with (self.connect() if connection is None else nullcontext(connection)) as active:
            rows = active.execute(f"SELECT key,value FROM settings WHERE key IN ({placeholders})", keys)
            return {row["key"]: json.loads(row["value"]) for row in rows}

    def write_settings(self, settings: dict[str, Any], *, connection=None) -> None:
        if not settings:
            return
        with (self.connect() if connection is None else nullcontext(connection)) as active:
            for key, value in settings.items():
                active.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                    (key, json.dumps(value, ensure_ascii=False)),
                )

    def update_settings(
        self, keys: tuple[str, ...], edit: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> None:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            saved = self.read_settings(*keys, connection=connection)
            self.write_settings(edit(saved), connection=connection)

    def list_project_snapshots(self) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute("""
                SELECT p.id, p.title, p.updated, p.data, cover.value AS cover_json, playlist.value AS playlist_json
                FROM projects AS p
                LEFT JOIN settings AS cover ON cover.key = 'studio_cover:' || p.id
                LEFT JOIN settings AS playlist ON playlist.key = 'studio_bgm_playlist:' || p.id
                ORDER BY p.updated DESC
            """)
            return [dict(row) for row in rows]

    def page_project_snapshots(self, page, page_size, keyword):
        source = "SELECT id, updated FROM projects"
        with closing(self.connect()) as connection:
            if keyword:
                needle = keyword.lower()

                def matches(title, fallback_title, book, category):
                    return any(needle in str(value or "").lower() for value in (
                        title or fallback_title or "未命名作品", book, category or "general",
                    ))

                connection.create_function("project_matches", 4, matches)
                source = """
                    SELECT id, updated FROM (
                        SELECT id, updated, title, CASE WHEN json_valid(data) THEN data ELSE '{}' END AS snapshot
                        FROM projects
                    )
                    WHERE project_matches(json_extract(snapshot, '$.title'), title,
                                          json_extract(snapshot, '$.book_name'), json_extract(snapshot, '$.category'))
                """
            rows = connection.execute(f"""
                WITH matched AS MATERIALIZED ({source}), totals AS (
                    SELECT count(*) AS total FROM matched
                ), selected AS (
                    SELECT id, updated FROM matched
                    ORDER BY updated DESC, id DESC
                    LIMIT :page_size OFFSET (
                        SELECT min(:page - 1, max(0, (total - 1) / :page_size)) * :page_size FROM totals
                    )
                )
                SELECT p.id, p.title, p.updated, p.data, cover.value AS cover_json, playlist.value AS playlist_json, totals.total
                FROM totals
                LEFT JOIN selected ON 1
                LEFT JOIN projects AS p ON p.id = selected.id
                LEFT JOIN settings AS cover ON cover.key = 'studio_cover:' || p.id
                LEFT JOIN settings AS playlist ON playlist.key = 'studio_bgm_playlist:' || p.id
                ORDER BY selected.updated DESC, selected.id DESC
            """, {"page": page, "page_size": page_size}).fetchall()
            total = rows[0]["total"]
            page = min(page, max(1, (total + page_size - 1) // page_size))
            return [dict(row) for row in rows if row["id"] is not None], page, total

    def project_titles(self, project_ids):
        project_ids = tuple(project_ids)
        if not project_ids:
            return {}
        with closing(self.connect()) as connection:
            rows = connection.execute("""
                SELECT id, title FROM projects WHERE id IN (SELECT value FROM json_each(?))
            """, (json.dumps(list(project_ids)),))
            titles = {row["id"]: row["title"] or "未命名作品" for row in rows}
            documents = self.read_settings(*(DOCUMENT_PREFIX + pid for pid in project_ids if is_copy_document(pid)),
                                           connection=connection)
            titles.update({key.removeprefix(DOCUMENT_PREFIX): value.get("title") or "未命名文案"
                           for key, value in documents.items()})
            return titles

    def project_links(self):
        with closing(self.connect()) as connection:
            rows = connection.execute("""
                SELECT id, title, json_extract(data, '$.parent_project_id') AS parent_project_id
                FROM projects WHERE json_valid(data) ORDER BY title, id
            """).fetchall()
        return [dict(row) for row in rows]

    def copy_documents(self):
        with closing(self.connect()) as connection:
            return [json.loads(row["value"]) for row in connection.execute(
                "SELECT value FROM settings WHERE key GLOB ? ORDER BY json_extract(value, '$.updated') DESC",
                (DOCUMENT_PREFIX + "copy-*",),
            )]

    def archived_project_ids(self) -> set[str]:
        # archive-assets writes the dated directory itself. The separate shot
        # backup writes a materials-* package, and creating a project only sets dir.
        with closing(self.connect()) as connection:
            rows = connection.execute("""
                SELECT substr(a.key, length('studio_archive_path:') + 1) AS id, a.value AS path
                FROM settings a LEFT JOIN settings d
                    ON d.key = 'studio_archive_dir:' || substr(a.key, length('studio_archive_path:') + 1)
                WHERE a.key GLOB 'studio_archive_path:*' AND json_valid(a.value)
                    AND (a.value = d.value OR d.value IS NULL OR d.value = '""')
            """)
            archived = set()
            for row in rows:
                path = json.loads(row["path"])
                if isinstance(path, str) and path.strip() and not re.fullmatch(r"materials-[0-9a-f]{16}", Path(path).name):
                    archived.add(row["id"])
            return archived

    def copy_project_links(self):
        archived = self.archived_project_ids()
        with closing(self.connect()) as connection:
            rows = connection.execute("""
                SELECT DISTINCT doc.value AS document_id, p.id, p.title
                FROM projects p JOIN settings s ON s.key = ? || p.id
                JOIN json_each(CASE WHEN json_valid(s.value) THEN s.value END, '$.documents') doc
                ORDER BY p.updated DESC, p.id
            """, (LINKS + ":",))
            projects = {}
            for row in rows:
                projects.setdefault(row["document_id"], []).append({
                    "id": row["id"], "title": row["title"], "archived": row["id"] in archived,
                })
            return projects

    def projects_linked_to_copy(self, document_id):
        archived = self.archived_project_ids()
        meta = self.setting(f"{META}:{document_id}", {})
        origin_project_id = str(meta.get("origin_project_id") or "") if isinstance(meta, dict) else ""
        with closing(self.connect()) as connection:
            rows = connection.execute("""
                SELECT p.id, p.title, s.value AS relation,
                    CASE
                        WHEN p.id = ? AND json_extract(s.value, '$.active.document_id') = ? THEN 4
                        WHEN p.id = ? AND json_extract(s.value, '$.active.document_id') IS NULL THEN 3
                        WHEN json_extract(s.value, '$.active.document_id') = ? THEN 2
                        WHEN p.id = ? THEN 1
                        ELSE 0
                    END AS priority
                FROM settings AS s JOIN projects AS p ON s.key = ? || p.id
                WHERE s.key GLOB ? AND EXISTS (
                    SELECT 1 FROM json_each(s.value, '$.documents') WHERE value = ?
                )
                ORDER BY priority DESC, p.updated DESC
            """, (
                origin_project_id, document_id,
                origin_project_id,
                document_id,
                origin_project_id,
                LINKS + ":", LINKS + ":*", document_id,
            )).fetchall()
            return [{
                "id": row["id"],
                "title": row["title"],
                "active": json.loads(row["relation"]).get("active"),
                "is_origin": row["id"] == origin_project_id,
                "archived": row["id"] in archived,
            } for row in rows]

    def recent_attempts(self, cutoff: str, *, limit: int) -> list[dict[str, Any]]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM attempts WHERE created >= ? ORDER BY created DESC LIMIT ?",
                (cutoff, limit),
            )
            return [dict(row) for row in rows]

    def comment_templates(self, defaults):
        rows = _comment_template_list(self.read_settings(*_COMMENT_TEMPLATE_KEYS), defaults)
        return visible_comment_templates(rows)

    def replace_comment_templates(self, templates):
        self.set_setting(_COMMENT_TEMPLATE_KEY, templates)

    @contextmanager
    def edit_comment_templates(self, defaults):
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")

            saved = self.read_settings(*_COMMENT_TEMPLATE_KEYS, connection=connection)
            templates = _comment_template_list(saved, defaults)
            yield templates
            self.write_settings({_COMMENT_TEMPLATE_KEY: templates}, connection=connection)

    def update_prompt_asset(
        self, kind: str, item_id: str, edit: Callable[[Any], tuple[dict[str, Any], Any]],
    ) -> dict[str, Any]:
        settings_key = _PROMPT_ASSET_SETTINGS[kind]
        history_key = _prompt_history_key(kind, item_id)
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            saved = self.read_settings(settings_key, history_key, connection=connection)
            item, updated = edit(saved.get(settings_key))
            history = saved.get(history_key, [])
            history.append({"id": uid(), "version": digest(item), "created": now(), "data": item})
            self.write_settings({settings_key: updated, history_key: history}, connection=connection)
        return item

    def prompt_history(self, kind: str, item_id: str) -> list[dict[str, Any]]:
        return list(reversed(self.setting(_prompt_history_key(kind, item_id), [])))

    def repair_project_mirrors(self):
        with self.connect() as connection:
            ids = [row["id"] for row in connection.execute("SELECT id FROM projects")]
        for pid in ids:
            self._publish_project_mirror(pid, preserve_previous=True)

    def project_mirror_pending(self, pid: str) -> bool:
        return pid in self._pending_mirrors

    def _mirror_lock_for(self, pid):
        with self._mirror_locks_guard:
            lock = self._mirror_locks.get(pid)
            if lock is None:
                self._mirror_locks[pid] = lock = threading.Lock()
            return lock

    def delete_project(self, project_id):
        pid = str(project_id or "").strip()
        with self._mirror_lock_for(pid):
            super().delete_project(pid)
            self._pending_mirrors.discard(pid)

    def _project_mirror_row(self, pid):
        with closing(self.connect()) as connection:
            return connection.execute("SELECT updated,data FROM projects WHERE id=?", (pid,)).fetchone()

    def _publish_project_mirror(self, pid: str, *, preserve_previous: bool = False) -> None:
        if not re.fullmatch(r"[a-f0-9]{32}", pid):
            return
        with self._mirror_lock_for(pid):
            try:
                row = self._project_mirror_row(pid)
                for _ in range(3):
                    if row is None:
                        break
                    data = parse_project_snapshot(row["data"])
                    if data.get("id") != pid:
                        raise ValueError("Project snapshot ID does not match")
                    self._write_project_mirror(pid, data, preserve_previous)
                    preserve_previous = False
                    latest = self._project_mirror_row(pid)
                    if latest == row:
                        break
                    row = latest
                else:
                    self._pending_mirrors.add(pid)
                    return
                self._pending_mirrors.discard(pid)
            except (OSError, ValueError, sqlite3.Error):
                self._pending_mirrors.add(pid)
                logger.exception("Could not publish project mirror for %s", pid)

    def _write_project_mirror(self, pid: str, data: dict[str, Any], preserve_previous: bool) -> None:
        projects_root = (self.root / "projects").resolve()
        folder = projects_root / pid
        mirror = folder / "project.json"
        if not projects_root.is_relative_to(self.root.resolve()) or folder.resolve() != folder or mirror.is_symlink():
            raise ValueError("Invalid project mirror path")
        if mirror.is_file():
            previous = mirror.read_bytes()
            try:
                old_data = parse_project_snapshot(previous.decode("utf-8-sig"))
                if old_data == data:
                    return
            except (UnicodeError, ValueError):
                old_data = {}
            if preserve_previous or old_data.get("id") != pid:
                recovered = folder / f"project.recovery-{uid()}.json"
                with recovered.open("xb") as backup:
                    backup.write(previous)
                    backup.flush()
                    os.fsync(backup.fileno())
        _write_json_with_retry(mirror, data)

    def read_copy_snapshot(self, manifest: Path) -> dict[str, Any]:
        projects_root = (self.root / "projects").resolve()
        if manifest.parent.is_relative_to(projects_root):
            pid = manifest.parent.name
            if manifest.parent.parent != projects_root or not re.fullmatch(r"[a-f0-9]{32}", pid):
                raise ValueError("请选择有效的本机项目目录")
            with self.connect() as connection:
                row = connection.execute("SELECT data FROM projects WHERE id=?", (pid,)).fetchone()
            if row is None:
                raise ValueError("本机项目没有已保存的记录")
            data = parse_project_snapshot(row["data"])
            if data.get("id") != pid:
                raise ValueError("本机项目记录与目录不匹配")
            return data
        if not manifest.is_file():
            raise ValueError("请选择旧项目目录或其中的 project.json")
        return parse_project_snapshot(manifest.read_text(encoding="utf-8-sig"))

    def import_workspace(self) -> Path:
        projects = (self.root / "projects").resolve()
        workspace = projects / ".studio-imports"
        if not projects.is_relative_to(self.root.resolve()) or workspace.resolve() != workspace:
            raise ValueError("项目导入暂存路径无效")
        workspace.mkdir(parents=True, exist_ok=True)
        return workspace

    def recover_project_imports(self) -> None:
        projects = (self.root / "projects").resolve()
        if not projects.is_relative_to(self.root.resolve()):
            return
        for marker in projects.glob(f"*/{_IMPORT_PENDING_MARKER}"):
            self.recover_project_import(marker.parent.name)

    def recover_project_import(self, pid: str) -> None:
        if not re.fullmatch(r"[a-f0-9]{32}", pid):
            return
        projects = (self.root / "projects").resolve()
        folder = projects / pid
        marker = folder / _IMPORT_PENDING_MARKER
        try:
            with self.connect() as connection:
                connection.execute("BEGIN IMMEDIATE")
                if (not projects.is_relative_to(self.root.resolve()) or folder.resolve() != folder
                        or marker.is_symlink() or not marker.is_file()):
                    return
                if connection.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone():
                    marker.unlink()
                else:
                    folder.rename(self.import_workspace() / f"recovered-{pid}-{uid()}")
        except (OSError, ValueError, sqlite3.Error):
            logger.exception("Could not recover project import for %s", pid)

    def load(self, pid, *, track_changes=True):
        with self.connect() as connection:
            if is_copy_document(pid):
                row = connection.execute("SELECT json_extract(value, '$.updated') AS updated, value AS data "
                                         "FROM settings WHERE key=?", (DOCUMENT_PREFIX + pid,)).fetchone()
            else:
                row = connection.execute("SELECT updated,data FROM projects WHERE id=?", (pid,)).fetchone()
        if not row:
            raise ValueError("项目不存在")
        project = decode_project_snapshot(parse_project_snapshot(row["data"]), pid, copy_nested=track_changes)
        project._stored_update = row["updated"]
        if track_changes:
            project._stored_snapshot = project.snapshot()
        return project

    @staticmethod
    def _project_llm_setting_key(project_id: str) -> str:
        return f"project_llm:{project_id}"

    def project_llm_spec(self, project_id: str):
        return self.setting(self._project_llm_setting_key(project_id), "")

    @staticmethod
    def copy_review_key(project_id: str) -> str:
        return f"{_COPY_REVIEW_SETTING}:{project_id}"

    def copy_review(self, project_id: str, text: str, *, settings=None) -> dict[str, Any]:
        key = self.copy_review_key(project_id)
        review = self.setting(key, {}) if settings is None else settings.get(key, {})
        if isinstance(review, dict) and review.get("hash") == digest(text):
            return review
        return {}

    def save_copy_review(self, project: Project, text: str, similarity: float | None) -> None:
        project._pending_studio_settings = {
            _COPY_REVIEW_SETTING: {"hash": digest(text), "similarity": similarity, "confirmed": now()},
        }
        self.save(project)

    def save(self, project, *, preserve_conflict=True, staged_copy: Path | None = None):
        require_valid_project(project)
        document = is_copy_document(project.id)
        if document and (project.shots or project.exports or staged_copy is not None):
            raise ValueError("文案创作资料不能保存分镜或剪辑草稿")
        remember_material_inputs(project)
        prior = getattr(project, "_stored_update", None)
        previous = getattr(project, "_stored_snapshot", {})
        settings = getattr(project, "_pending_studio_settings", {})
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if document:
                row = connection.execute("SELECT json_extract(value, '$.updated') AS updated FROM settings WHERE key=?",
                                         (DOCUMENT_PREFIX + project.id,)).fetchone()
            else:
                row = connection.execute("SELECT updated FROM projects WHERE id=?", (project.id,)).fetchone()
            if (row["updated"] if row else None) != prior:
                if preserve_conflict:
                    preserve_task_candidate(project)
                raise ProjectConflict()
            if not document and project.parent_project_id != (previous.get("parent_project_id") or ""):
                parent_id = project.parent_project_id
                visited = {project.id}
                while parent_id:
                    if parent_id in visited:
                        raise ProjectDataError("请选择同系列的前一集，不能选当前项目或后续项目")
                    visited.add(parent_id)
                    parent = connection.execute("""
                        SELECT json_extract(data, '$.parent_project_id') AS parent_id
                        FROM projects WHERE id=? AND json_valid(data)
                    """, (parent_id,)).fetchone()
                    if parent is None:
                        raise ProjectDataError("选中的上集项目不存在")
                    parent_id = parent["parent_id"]
            if LINKS in settings:
                # The header can switch a link without changing the project revision.
                current = self.read_settings(LINKS + ":" + project.id, connection=connection)
                old_docs = (current.get(LINKS + ":" + project.id) or {}).get("documents", [])
                new_docs = settings[LINKS]["documents"]
                if old_docs and old_docs != new_docs:
                    raise ProjectConflict()
                if not old_docs and new_docs and connection.execute("""
                    SELECT 1 FROM projects p JOIN settings s ON s.key = ? || p.id
                    JOIN json_each(s.value, '$.documents') doc WHERE doc.value = ? LIMIT 1
                """, (LINKS + ":", new_docs[0])).fetchone():
                    raise ProjectConflict()
            stamp = now()
            project.updated = stamp
            data = project.snapshot()
            if document:
                self.write_settings({DOCUMENT_PREFIX + project.id: data}, connection=connection)
            else:
                connection.execute(
                    "INSERT OR REPLACE INTO projects(id,title,updated,data) VALUES(?,?,?,?)",
                    (project.id, project.title, stamp, json.dumps(data, ensure_ascii=False)),
                )
            if hasattr(project, "_pending_llm_model"):
                connection.execute(
                    "INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                    (self._project_llm_setting_key(project.id), json.dumps(project._pending_llm_model, ensure_ascii=False)),
                )
            for key, value in settings.items():
                connection.execute("INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)",
                                   (key + ":" + project.id, json.dumps(value, ensure_ascii=False)))
            if staged_copy is not None:
                # Publish complete assets before the row becomes visible to readers.
                destination = self.import_workspace().parent / project.id
                if prior is not None or destination.exists() or destination.is_symlink():
                    raise ProjectConflict()
                (staged_copy / _IMPORT_PENDING_MARKER).touch(exist_ok=False)
                staged_copy.rename(destination)
        project._stored_update = stamp
        project._stored_snapshot = data
        project._pending_studio_settings = {}
        if document:
            meta = settings.get("studio_copy_meta") if isinstance(settings.get("studio_copy_meta"), dict) else None
            prog = settings.get("studio_copy_progress") if isinstance(settings.get("studio_copy_progress"), dict) else None
            self.copy_store.upsert_document(
                project.id,
                str(project.title or "未命名文案"),
                str(project.book_name or ""),
                stamp,
                origin_project_id=str(meta.get("origin_project_id") or "") if meta else None,
                origin_project_title=str(meta.get("origin_project_title") or "") if meta else None,
                progress=prog,
                meta=meta,
            )
            if isinstance(settings.get("studio_copy_versions"), list):
                for entry in settings["studio_copy_versions"]:
                    if isinstance(entry, dict) and entry.get("id"):
                        self.copy_store.overwrite_version(project.id, entry)
            return
        self._publish_project_mirror(project.id)
        archive_changed = "studio_archive_root" in settings
        if (self.on_materials_saved and project.shots and all(shot.image and shot.audio for shot in project.shots)
                and (archive_changed or any(previous.get(key) != data.get(key) for key in ("shots", "exports")))):
            self.on_materials_saved(project.id)


store = StudioStore(LIVE_DATA_DIR)


class StudioPromptLibrary(PromptLibrary):
    @staticmethod
    def record(kind, item, item_id):
        if task := active_task.get():
            version = digest(item)
            usage = {"kind": kind, "id": str(item_id), "version": version}
            if usage not in task.setdefault("prompt_versions", []):
                task["prompt_versions"].append(usage)

    def prompt_catalog(self):
        reader = copy.copy(self)
        reader.sync_overrides()
        return reader.data

    def get(self, pid, **variables):
        # The inherited renderer refreshes its data in place. Keep that refresh local to this read.
        reader = copy.copy(self)
        text = PromptLibrary.get(reader, pid, **variables)
        self.record("prompt", reader.data[str(pid)], pid)
        return text

    def style(self, sid, custom=None):
        style = super().style(sid, custom)
        self.record("style", style, sid)
        return style


prompts = StudioPromptLibrary(store)

def _merge_builtin_profiles(saved: Any, deleted_ids: list[str]) -> list[dict[str, Any]]:
    deleted = set(deleted_ids)
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if isinstance(saved, list):
        for p in saved:
            if (
                not isinstance(p, dict)
                or p.get("provider") == "modelscope"
                or p.get("id") == "image-modelscope"
                or p.get("id") in deleted
            ):
                continue
            pid = str(p.get("id") or "")
            if pid and pid in seen_ids:
                continue
            if pid:
                seen_ids.add(pid)
            items.append(copy.deepcopy(p))
    defaults_by_id = {p["id"]: p for p in DEFAULT_PROFILES if isinstance(p, dict)}
    for p in items:
        bundled = defaults_by_id.get(p.get("id"))
        if bundled:
            for field in ("kind", "provider"):
                if field in bundled:
                    p[field] = bundled[field]
    known = {p.get("id") for p in items}
    for p in DEFAULT_PROFILES:
        if p["id"] not in known and p["id"] not in deleted:
            items.append(copy.deepcopy(p))
            known.add(p["id"])
    return items


def _read_profile_registry(*, connection=None) -> tuple[list[dict[str, Any]], list[str]]:
    settings = store.read_settings("profiles", "deleted_profile_ids", connection=connection)
    raw = settings.get("profiles")
    deleted = list(settings.get("deleted_profile_ids") or [])
    return _merge_builtin_profiles(raw if isinstance(raw, list) else DEFAULT_PROFILES, deleted), deleted


def list_profiles(*, include_retired: bool = False) -> list[dict[str, Any]]:
    profiles, _ = _read_profile_registry()
    if include_retired:
        return profiles
    return [p for p in profiles if new_selectable_profile(p)]


@contextmanager
def edit_profile_registry():
    with store.connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        profiles, deleted = _read_profile_registry(connection=connection)
        previous_profiles = copy.deepcopy(profiles)
        previous_deleted = deleted.copy()
        yield profiles, deleted
        changes = {}
        if deleted != previous_deleted:
            changes["deleted_profile_ids"] = deleted
        if profiles != previous_profiles:
            changes["profiles"] = profiles
        store.write_settings(changes, connection=connection)


def remove_profile(pid: str) -> bool:
    with edit_profile_registry() as (profiles, deleted):
        remaining = [profile for profile in profiles if profile.get("id") != pid]
        if len(remaining) == len(profiles):
            return False
        deleted.append(pid)
        profiles[:] = remaining
    return True


def save_discovered_models(source: dict[str, Any], models: list[str]) -> bool:
    connection_fields = ("provider", "base_url", "secret_ref", "proxy_mode")
    with edit_profile_registry() as (profiles, _):
        target = next((profile for profile in profiles if profile.get("id") == source["id"]), None)
        if target is None or any(target.get(key) != source.get(key) for key in connection_fields):
            return False
        target["available_models"] = models
    return True


def _profile_for_required_kind(profile: dict[str, Any], kind: str) -> dict[str, Any]:
    if not profile_supports_kind(profile, kind):
        names = {"llm": "文案模型", "image": "绘图服务", "tts": "配音服务"}
        raise ValueError(f"{names.get(kind, kind)}的配置用途不匹配，请在系统设置中重新选择")
    return profile_for_kind(profile, kind)


def get_profile_by_id(pid: str, expected_kind: str | None = None) -> dict[str, Any]:
    for profile in list_profiles(include_retired=True):
        if profile.get("id") == pid:
            return _profile_for_required_kind(profile, expected_kind) if expected_kind else copy.deepcopy(profile)
    raise ValueError("API 配置不存在，请在系统设置中重新选择")


_ModelSelection = tuple[dict[str, Any], list[str]]


def get_profile(kind: str) -> dict[str, Any]:
    return resolve_model(kind)


def model_preference_keys(kind: str) -> tuple[str, str]:
    return "active_" + kind, "audio_model" if kind == "tts" else kind + "_model"


def _configured_model(kind: str, settings: dict[str, Any]) -> tuple[str, str] | None:
    active_key, model_key = model_preference_keys(kind)
    active = str(settings.get(active_key) or "").strip()
    if not active:
        return None
    provider_id, _, inline_model = active.partition("::")
    model = str(settings.get(model_key) or "").strip() or inline_model.strip()
    return provider_id.strip(), model


def model_preference_for_client(
    kind: str, settings: dict[str, Any], profiles: list[dict[str, Any]],
) -> tuple[str, str]:
    configured = _configured_model(kind, settings)
    if configured is None:
        fallback = first_available_model(kind, profiles)
        if fallback is None:
            _, model_key = model_preference_keys(kind)
            return "", str(settings.get(model_key) or "").strip()
        profile, _ = fallback
        return str(profile["id"]), profile["model"]

    provider_id, model = configured
    if model:
        return provider_id, model
    profile = next((row for row in profiles if row["id"] == provider_id), None)
    if profile is None:
        return provider_id, ""
    projected = profile_for_kind(profile, kind)
    enabled = projected.get("enabled_models") or []
    return provider_id, str(projected.get("model") or (enabled[0] if enabled else ""))


def _default_model_selection(kind: str) -> _ModelSelection:
    settings = store.read_settings(*model_preference_keys(kind))
    configured = _configured_model(kind, settings)
    if configured is not None:
        provider_id, model = configured
        return _resolve_model_selection(kind, f"{provider_id}::{model}")
    selection = first_available_model(kind, list_profiles())
    if selection is None:
        raise ValueError(f"未找到可用的 {kind} 配置，请先在系统设置中配置")
    return selection


def first_available_model(kind: str, profiles: list[dict[str, Any]]) -> _ModelSelection | None:
    for raw in profiles:
        if not profile_supports_kind(raw, kind):
            continue
        declared = declared_models(raw)
        choices = [model for model, kinds in declared.items() if kind in kinds]
        if choices:
            profile = profile_for_kind(raw, kind)
            if profile.get("model") not in choices:
                profile["model"] = choices[0]
            return profile, declared[profile["model"]]
    return None


def resolve_model(kind: str, spec: str = "") -> dict[str, Any]:
    profile, _ = _resolve_model_selection(kind, spec)
    return profile


def _resolve_model_selection(kind: str, spec: str) -> _ModelSelection:
    if not spec:
        return _default_model_selection(kind)
    pid, _, model = spec.partition("::")
    raw = get_profile_by_id(pid.strip())
    profile = _profile_for_required_kind(raw, "llm" if kind == "vision" else kind)
    if retired_profile_reason(profile):
        raise ValueError("所选供应商已停用，请重新选择")
    if model.strip():
        profile["model"] = model.strip()
    capabilities = declared_models(raw).get(profile.get("model", ""), [])
    if kind not in capabilities:
        raise ValueError("此模型未启用对应能力，请在供应商设置中确认用途")
    return profile, capabilities


def declared_models(profile):
    kinds = profile_kinds(profile)
    configured = profile.get("model_capabilities") or {}
    if not isinstance(configured, dict):
        configured = {}
    result = {}
    enabled = profile.get("enabled_models") or [profile.get("model")]
    for model in enabled:
        if not isinstance(model, str) or not model:
            continue
        allowed = configured.get(model, [])
        if not isinstance(allowed, list):
            allowed = []
        capabilities = [kind for kind in allowed if kind in (*kinds, "vision", "image_text")]
        if not capabilities and len(kinds) == 1 and model not in configured:
            capabilities = list(kinds)
        elif not capabilities and model not in configured and model == profile.get("model") and profile.get("kind") in kinds:
            capabilities = [profile["kind"]]
        if ("image" in capabilities and model in {"gpt-image-2", "gpt-image-2.5-sunburst", "gpt-image-2.5-flare",
                                                    "doubao-seedream-4-0-250828", "doubao-seedream-5-0-260128"}
                and model not in configured):
            capabilities.append("image_text")
        result[model] = capabilities
    return result


def get_image_profile(project: Project | None = None, *, require_text: bool = False) -> dict[str, Any]:
    spec = str(project.image_profile_id or "") if project else ""
    profile, capabilities = _resolve_model_selection("image", spec)
    if require_text and "image_text" not in capabilities:
        raise ValueError("当前绘图模型未声明带字封面能力，请在供应商设置中选择支持该能力的模型")
    return profile


def get_tts_profile(project: Project | None = None) -> dict[str, Any]:
    return resolve_model("tts", str(project.tts_profile_id or "") if project else "")


def material_model_input(kind, spec):
    try:
        config = resolve_model(kind, spec)
        return [config.get(key, "") for key in ("id", "model", "provider", "base_url", "quality")]
    except ValueError:
        return []


def material_style_input(style_id):
    styles = store.setting("custom_styles", []) or []
    try:
        return PromptLibrary.style(prompts, style_id, styles if isinstance(styles, list) else [])
    except ValueError:
        return {}


def material_inputs(project, *, model=material_model_input, style=material_style_input):
    return {
        "image": [project.style_id, style(project.style_id), project.ratio, project.resolution,
                  model("image", str(project.image_profile_id or ""))],
        "audio": [project.voice_id, project.speed, model("tts", str(project.tts_profile_id or ""))],
    }


def input_fingerprint(shot, kind, inputs):
    return digest([shot.text, *([shot.prompt, shot.reference] if kind == "image" else []), inputs[kind]])


def latest_material_entry(entries, path):
    if not isinstance(entries, list):
        return None
    return next((entry for entry in reversed(entries) if isinstance(entry, dict) and entry.get("path") == path), None)


def material_entry(shot, kind):
    return latest_material_entry(getattr(shot, f"{kind}_history"), getattr(shot, kind))


def remember_material_inputs(project):
    if not any(shot.image or shot.audio for shot in project.shots):
        return
    before = getattr(project, "_stored_snapshot", None)
    baseline = Project.from_dict(before) if before else project
    by_id = {shot.id: shot for shot in baseline.shots}
    current_inputs = material_inputs(project)
    baseline_inputs = current_inputs if not before else material_inputs(baseline)
    for shot in project.shots:
        previous = by_id.get(shot.id)
        for kind in ("image", "audio"):
            path = getattr(shot, kind)
            if not path:
                continue
            entry = material_entry(shot, kind)
            if entry is not None and entry.get("studio_input_hash"):
                continue
            if entry is None:
                entry = {"path": path, "source": "existing"}
                getattr(shot, kind + "_history").append(entry)
            if previous and getattr(previous, kind) == path:
                old_entry = material_entry(previous, kind)
                entry["studio_input_hash"] = (old_entry or {}).get("studio_input_hash") or input_fingerprint(previous, kind, baseline_inputs)
            else:
                entry["studio_input_hash"] = input_fingerprint(shot, kind, current_inputs)


def stale_materials(project, *, get_inputs=material_inputs):
    inputs = None
    stale = {}
    for shot in project.shots:
        for kind in ("image", "audio"):
            if not getattr(shot, kind):
                continue
            entry = material_entry(shot, kind)
            if not entry or not entry.get("studio_input_hash"):
                continue
            if inputs is None:
                inputs = get_inputs(project)
            current = input_fingerprint(shot, kind, inputs)
            known = (entry["studio_input_hash"], entry.get("studio_accepted_hash"))
            if current in known:
                continue
            moved = entry.get("studio_moved_reference") if kind == "image" else None
            if isinstance(moved, dict) and moved.get("current") == shot.reference and any(
                digest([shot.text, shot.prompt, path, inputs["image"]]) in known for path in moved.get("previous", [])
            ):
                continue
            stale.setdefault(shot.id, []).append(kind)
    return stale


def record_cache_hit(kind, config):
    if task := active_task.get():
        task.setdefault("cache_hits", []).append({"kind": kind, "provider": config.get("id"),
                                                 "model": config.get("model"), "created": now()})


def llm_choices_for_client(profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    choices: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for profile in profiles:
        pid = profile["id"]
        pname = profile.get("name") or pid
        for m, capabilities in profile["declared_models"].items():
            if "llm" not in capabilities:
                continue
            key = (pid, m)
            if key in seen:
                continue
            seen.add(key)
            label = f"{pname} · {m}" if m else pname
            choices.append(
                {
                    "profile_id": pid,
                    "profile_name": pname,
                    "model": m,
                    "label": label,
                    "has_key": profile["has_key"],
                }
            )
    return choices


def sanitize_profile_for_client(profile: dict[str, Any]) -> dict[str, Any]:
    item = copy.deepcopy(profile)
    item.pop("api_key", None)
    item.pop("key", None)
    secret_ref = str(item.get("secret_ref") or item.get("id") or "")
    item["secret_ref"] = secret_ref
    if item.get("provider") == "codex-cli":
        item["has_key"] = bool(find_codex_executable())
    else:
        item["has_key"] = bool(secret_ref and Secrets.get(secret_ref))

    # Normalize kinds for frontend: map internal "tts" -> UI "audio" while keeping deduplicated order
    raw_kinds = profile_kinds(item)
    ui_kinds: list[str] = []
    for k in raw_kinds:
        uk = "audio" if k == "tts" else k
        if uk not in ui_kinds:
            ui_kinds.append(uk)
    # Also preserve explicit "audio" if caller stored it in kinds
    if isinstance(profile.get("kinds"), list) and "audio" in profile["kinds"] and "audio" not in ui_kinds:
        ui_kinds.append("audio")
    item["kinds"] = ui_kinds

    # Ensure built-in profiles expose their default model in enabled_models & available_models
    primary_model = str(item.get("model") or "").strip()
    avail = [str(m).strip() for m in (item.get("available_models") or []) if str(m or "").strip()]
    enabled = [str(m).strip() for m in (item.get("enabled_models") or []) if str(m or "").strip()]
    if primary_model:
        if not enabled:
            enabled = [primary_model]
        if primary_model not in avail:
            avail = [primary_model] + avail
    for m in enabled:
        if m not in avail:
            avail.append(m)
    item["available_models"] = avail
    item["enabled_models"] = enabled
    item["declared_models"] = declared_models(profile)
    return item


class CancelToken(BaseCancelToken):
    def cancel(self) -> None:
        self.event.set()


EXECUTING_TASK_STATUSES = frozenset({"running", "cancelling"})
ACTIVE_TASK_STATUSES = EXECUTING_TASK_STATUSES | {"queued"}
RECOVERABLE_TASK_STATUSES = ACTIVE_TASK_STATUSES | {"pending"}


class TaskEventBus:
    """In-process pub/sub bus for streaming task updates over SSE."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append((loop, q))
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._subscribers = [(lp, sq) for lp, sq in self._subscribers if sq is not q]

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            subs = list(self._subscribers)
        for loop, q in subs:
            if loop.is_closed():
                continue
            def _put(queue=q, item=event):
                if queue.full():
                    try:
                        queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    queue.put_nowait(item)
                except asyncio.QueueFull:
                    pass
            try:
                loop.call_soon_threadsafe(_put)
            except RuntimeError:
                continue


class TaskManager:
    """Run tasks in this process and retain their records across restarts."""

    def __init__(self, journal_dir: Path) -> None:
        self._journal_dir = journal_dir
        self._tasks: dict[str, dict[str, Any]] = {}
        self._handles: dict[str, asyncio.Task[Any]] = {}
        self._pending: dict[str, Callable[[], Awaitable[None]]] = {}
        self._tokens: dict[str, CancelToken] = {}
        self._durable_checks: dict[str, Callable[[], bool]] = {}
        self.on_plan_change: Callable[[], None] | None = None
        self.events = TaskEventBus()
        self._suspended = False
        self._lock = threading.RLock()
        self._journal_summary_lock = threading.Lock()
        self._journal_summaries = {}

    @property
    def queue(self) -> QueueStore:
        if not hasattr(self, "_queue"):
            self._queue = QueueStore(self._journal_dir.parent / "studio-queue.sqlite3")
        return self._queue

    def current_cancel_check(self) -> None:
        record = active_task.get()
        if record is not None and (token := self._tokens.get(record["id"])):
            token.check()

    def mark_side_effect(self) -> None:
        record = active_task.get()
        if record is not None and record.get("durable") and not record.get("effect_started"):
            record["effect_started"] = True
            self.queue.save_task(record)

    def resource_wait(self, change: int) -> None:
        record = active_task.get()
        if record is not None:
            record["waiting_resources"] = max(0, record.get("waiting_resources", 0) + change)

    @staticmethod
    def _stopped_result(record):
        if record.get("outcome_unknown"):
            return {"status": "review_required", "message": "任务已停止，服务商结果待核对"}
        for attempt_id in record.get("provider_attempts", []):
            try:
                attempt = store.attempt_by_id(attempt_id)
            except sqlite3.Error:
                return {"status": "review_required", "message": "任务已停止，服务商结果待核对"}
            if attempt and attempt["status"] in {"running", "uncertain", "interrupted", "waiting_remote"}:
                return {"status": "review_required", "message": "任务已停止，服务商结果待核对"}
            if attempt and attempt["status"] == "cancelled" and attempt.get("remote_id"):
                return {"status": "review_required", "message": "任务已停止，服务商结果待核对"}
        return {"status": "cancelled", "error": "已停止当前任务", "message": "已停止当前任务"}

    async def suspend(self):
        self._suspended = True
        handles = tuple(self._handles.values())
        for handle in handles:
            handle.cancel()
        if handles:
            await asyncio.gather(*handles, return_exceptions=True)
        self._tasks.clear()
        self._pending.clear()
        self._durable_checks.clear()
        self._tokens.clear()
        self._handles.clear()

    def resume(self):
        self._suspended = False

    def _read_record(self, tid: str) -> dict[str, Any] | None:
        if not re.fullmatch(r"[a-f0-9]{32}", tid):
            return None
        try:
            raw = (self._journal_dir / f"{tid}.json").read_text(encoding="utf-8")
            # Older journals could contain non-JSON numeric constants.
            record = json.loads(raw, parse_constant=lambda _: None)
            if isinstance(record, dict) and record.get("id") == tid and isinstance(record.get("created"), str):
                return record
        except FileNotFoundError:
            pass
        except (ValueError, OSError):
            logger.exception("Could not read task record %s", tid)
        return None

    def _persist(self, record: dict[str, Any]) -> None:
        _write_json_with_retry(self._journal_dir / f"{record['id']}.json", record)

    def _persist_progress(self, record: dict[str, Any]) -> None:
        if record.get("durable"):
            self.queue.save_task(record)
        try:
            self._persist(record)
        except (OSError, ValueError, TypeError):
            logger.exception("Could not write task record %s", record["id"])
        if self.on_plan_change and record.get("plan_owner") and record["status"] not in ACTIVE_TASK_STATUSES:
            self.on_plan_change()
        self.events.publish({
            "id": record.get("id", ""),
            "type": record.get("type", ""),
            "project_id": record.get("project_id", ""),
            "status": record.get("status", ""),
            "phase": record.get("phase", ""),
            "percent": record.get("percent", 0),
            "progress": record.get("progress", 0),
            "message": record.get("message", ""),
            "error": record.get("error", ""),
            "checkpoint_revision": record.get("checkpoint_revision", 0),
            "updated": record.get("updated", ""),
        })

    def recover(self) -> None:
        for path in self._journal_dir.glob("*.json"):
            record = self._read_record(path.stem)
            if record is None:
                continue
            status = record.get("status")
            if isinstance(status, str) and status.lower() in RECOVERABLE_TASK_STATUSES:
                record.update(status="interrupted", message="工作台已重启，请核对结果后手动重试", updated=now())
                self._persist_progress(record)

    def submit(
        self,
        task_type: str,
        coro_factory: Callable[[CancelToken, Callable[..., None]], Awaitable[Any]],
        *,
        initial_message: str = "任务已启动…",
        project_id: str = "",
        lane: str = "",
        operation: str = "",
        phase: str = "",
        duplicate_policy: str = "dedup",
    ) -> dict[str, Any]:
        policy = str(duplicate_policy or "dedup").strip().lower()
        spec = submission.get()
        if spec and spec.kind != task_type:
            spec = None
        if spec is not None and policy == "dedup" and not spec.restore_id:
            existing = spec.queue.matching_task(project_id, task_type, operation, spec.signature)
            if existing is not None:
                if not spec.request.get("plan_step") and existing.get("plan_owner"):
                    matching = self._tasks.get(existing["id"], existing)
                    matching["manual_interest"] = True
                    self._persist_progress(matching)
                return self.get(existing["id"]) or existing
        if operation and not (spec and spec.restore_id):
            matching = [
                entry for entry in self._tasks.values()
                if entry["project_id"] == project_id
                and entry["type"] == task_type
                and entry.get("operation") == operation
                and entry["status"] in ACTIVE_TASK_STATUSES
                and (policy != "dedup" or spec is None or entry.get("input_signature") == spec.signature)
            ]
            if matching:
                if policy == "replace":
                    for old in matching:
                        if old["status"] == "queued":
                            old_id = old["id"]
                            self._pending.pop(old_id, None)
                            tok = self._tokens.pop(old_id, None)
                            if tok:
                                tok.cancel()
                            old.update(status="cancelled", message="已被新提交的同名任务覆盖", updated=now())
                            self._persist_progress(old)
                elif policy == "wait":
                    pass
                else:
                    return copy.deepcopy(matching[0])
        while len(self._tasks) >= 100:
            finished = next((key for key, entry in self._tasks.items() if entry["status"] not in ACTIVE_TASK_STATUSES), None)
            if finished is None:
                raise TaskBusy("工作台正在处理较多任务，请稍等")
            self._tasks.pop(finished)
        tid = spec.restore_id if spec and spec.restore_id else uid()
        stamp = now()
        recovered = spec.queue.task(tid) if spec and spec.restore_id else None
        record: dict[str, Any] = {
            "id": tid,
            "type": task_type,
            "project_id": project_id,
            "status": "queued",
            "lane": lane,
            "operation": operation,
            "stage": 0,
            "phase": phase,
            "phases": [phase] if phase else [],
            "phase_started": stamp,
            "work": None,
            "waiting_for": [],
            "percent": 0,
            "progress": 0,
            "message": "排队中",
            "result": None,
            "error": "",
            "created": recovered["record"]["created"] if recovered else stamp,
            "updated": stamp,
        }
        token = CancelToken()
        if spec is not None:
            record.update(durable=True, input_signature=spec.signature, effect_started=False)
            if recovered:
                record["provider_attempts"] = recovered["record"].get("provider_attempts", [])
            if spec.resume_attempt:
                record.update(resume_attempt=spec.resume_attempt, effect_started=True)
            link = spec.request.get("plan_step")
            if link:
                record.update(plan_owner=link[0], manual_interest=bool(recovered and recovered["record"].get("manual_interest")))
            if recovered is None:
                spec.queue.put_task(record, spec.request, spec.signature)
            self._durable_checks[tid] = spec.check_input
            self._persist_progress(record)
        else:
            self._persist(record)
        self._tasks[tid] = record
        self._tokens[tid] = token
        last_persisted = time.monotonic()

        def update_progress(
            message: str | None = None,
            *,
            stage: int | None = None,
            percent: int | None = None,
            phase: str | None = None,
            work: tuple[int, int, str] | None = None,
            checkpoint: dict[str, Any] | None = None,
        ) -> None:
            nonlocal last_persisted
            with self._lock:
                if record["status"] != "running":
                    return
                phase_changed = phase is not None and phase != record["phase"]
                if phase_changed:
                    record.update(phase=phase, phase_started=now(), work=None)
                    if phase not in record["phases"]:
                        record["phases"].append(phase)
                if work is not None:
                    completed, total, unit = work
                    record["work"] = {"completed": completed, "total": total, "unit": unit}
                if message is not None:
                    record["message"] = str(message)
                if stage is not None:
                    record["stage"] = int(stage)
                if percent is not None:
                    pct = max(0, min(100, int(percent)))
                    record["percent"] = pct
                    record["progress"] = pct
                if checkpoint is not None:
                    record["checkpoint"] = copy.deepcopy(checkpoint)
                    record["checkpoint_revision"] = record.get("checkpoint_revision", 0) + 1
                record["updated"] = now()
                if checkpoint is not None or phase_changed or time.monotonic() - last_persisted >= 2:
                    self._persist_progress(record)
                    last_persisted = time.monotonic()

        async def _runner() -> None:
            context = active_task.set(record)
            record["message"] = initial_message
            completion: dict[str, Any] = {}
            try:
                token.check()
                result = await coro_factory(token, update_progress)
                if not token.event.is_set():
                    try:
                        json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
                    except (TypeError, ValueError, RecursionError) as exc:
                        raise ValueError("任务结果无法记录，请核对项目后再重试") from exc
            except asyncio.CancelledError:
                if record.get("durable") and not token.event.is_set():
                    completion = {"status": "running" if record.get("effect_started") else "queued",
                                  "message": "工作台关闭，重启后恢复处理"}
                else:
                    completion = self._stopped_result(record)
            except Cancelled:
                completion = self._stopped_result(record)
            except Exception as exc:
                try:
                    error = str(getattr(exc, "detail", "") or exc)
                except Exception:
                    error = ""
                error = error or type(exc).__name__
                needs_review = record.get("resume_attempt") or record.get("outcome_unknown")
                completion = {"status": "review_required" if needs_review else "failed", "error": error,
                              "message": f"结果待核对：{error}" if needs_review else f"失败：{error}"}
                logger.exception("Task %s (%s) failed", tid, task_type)
            else:
                completion = {"status": "succeeded", "percent": 100, "progress": 100, "result": result}
                if record.get("outcome_unknown"):
                    completion.update(status="review_required", message="部分请求结果待核对")
            finally:
                active_task.reset(context)
                with self._lock:
                    if completion.get("status") == "succeeded":
                        if token.event.is_set():
                            completion = self._stopped_result(record)
                        elif not record["message"] or record["message"] == initial_message:
                            completion["message"] = "已完成"
                    record.update(completion, updated=now())
                    if record["status"] == "succeeded":
                        record.pop("checkpoint", None)
                    self._persist_progress(record)
                self._tokens.pop(tid, None)
                self._handles.pop(tid, None)
                self._durable_checks.pop(tid, None)
                self._start_ready()

        self._pending[tid] = _runner
        self._start_ready()
        return copy.deepcopy(record)

    def _start_ready(self) -> None:
        if self._suspended:
            return
        busy = [entry for entry in self._tasks.values() if entry["status"] in EXECUTING_TASK_STATUSES]
        for tid, run in list(self._pending.items()):
            entry = self._tasks[tid]
            blockers = [
                {key: other[key] for key in ("id", "type", "operation", "status")}
                for other in busy
                if self._conflicts(entry, other)
            ]
            if not blockers and entry["type"] == "intake":
                active_intakes = [other for other in busy if other["type"] == "intake"
                                  and other["status"] in EXECUTING_TASK_STATUSES]
                if len(active_intakes) >= 3:
                    blockers = [{key: other[key] for key in ("id", "type", "operation", "status")}
                                for other in active_intakes]
            if blockers:
                if entry["waiting_for"] != blockers:
                    entry["waiting_for"] = blockers
                    self._persist_progress(entry)
                # Earlier queued operations also reserve their place against conflicting work.
                busy.append(entry)
                continue
            check_input = self._durable_checks.get(tid)
            if check_input:
                owner = entry.get("plan_owner")
                if owner and not entry.get("manual_interest"):
                    plan = self.queue.plan(owner)
                    if plan and plan["status"] in {"paused", "cancelled"}:
                        self._pending.pop(tid)
                        self._tokens.pop(tid, None)
                        self._durable_checks.pop(tid, None)
                        entry.update(status="cancelled", message="项目已停止派发", updated=now())
                        self._persist_progress(entry)
                        continue
                try:
                    current = check_input()
                except Exception:
                    logger.exception("Could not validate queued inputs for %s", tid)
                    current = False
                if not current:
                    self._pending.pop(tid)
                    self._tokens.pop(tid, None)
                    self._durable_checks.pop(tid, None)
                    entry.update(status="waiting_confirmation", message="任务输入已变化，请核对后重试", updated=now())
                    self._persist_progress(entry)
                    continue
            self._pending.pop(tid)
            stamp = now()
            entry.update(status="running", message="正在启动…", updated=stamp, phase_started=stamp, waiting_for=[])
            if entry.get("durable"):
                self.queue.save_task(entry, claimed=True)
            self._persist_progress(entry)
            busy.append(entry)
            self._handles[tid] = asyncio.get_running_loop().create_task(run())

    @staticmethod
    def _conflicts(entry, other):
        if not entry["project_id"] or entry["project_id"] != other["project_id"]:
            return False
        kinds = {entry["type"], other["type"]}
        if "split" in kinds and kinds.intersection({"images", "cover_generate"}):
            return False
        if entry["lane"] and other["lane"] and entry["lane"] != other["lane"]:
            return False
        if entry["type"] == other["type"] and entry["type"] in {"images", "tts"}:
            shot, other_shot = entry["operation"], other["operation"]
            if shot and other_shot and "batch" not in {shot, other_shot} and shot != other_shot:
                return False
        return True

    def get(self, tid: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._tasks.get(tid)
            if rec:
                return copy.deepcopy(rec)
            if hasattr(self, "_queue") and (durable := self.queue.task(tid)):
                return durable["record"]
            return self._read_record(tid)

    def list_all(self, limit: int = 50, *, project_id: str = "", summary: bool = False,
                 task_type: str = "") -> list[dict[str, Any]]:
        if limit <= 0:
            return []
        def matches(record):
            return (not project_id or record.get("project_id") == project_id) and (
                not task_type or record.get("type") == task_type)

        with self._lock:
            recent = {tid: record for tid, record in self._tasks.copy().items()
                      if matches(record)}
            paths = []
            for path in self._journal_dir.glob("*.json"):
                try:
                    paths.append((path.stat().st_mtime_ns, path))
                except OSError:
                    continue
            remaining = limit
            for _, path in sorted(paths, key=lambda item: item[0], reverse=True):
                record = recent.get(path.stem) or self._read_record(path.stem)
                if record is None or not matches(record):
                    continue
                recent[path.stem] = record
                remaining -= 1
                if not project_id and not remaining:
                    break
            rows = sorted(recent.values(), key=lambda r: r["created"], reverse=True)
            if not project_id and hasattr(self, "_queue"):
                recent.update({row["id"]: row for row in self.queue.recent_tasks(limit)
                               if row["id"] not in self._tasks and matches(row)})
                rows = sorted(recent.values(), key=lambda row: row["created"], reverse=True)
            return [copy.deepcopy(self._list_summary(row) if summary else row) for row in rows[:limit]]

    @staticmethod
    def _list_summary(row):
        summary = {key: value for key, value in row.items() if key not in ("result", "checkpoint")}
        result = row.get("result")
        if not isinstance(result, dict):
            return summary
        if result.get("errors"):
            summary["result"] = {"errors": result["errors"]}
        if row["status"] == "succeeded" and (preview := TaskManager._result_preview(row, result)):
            summary["preview"] = preview
        return summary

    @staticmethod
    def _result_preview(row, result):
        kind = row.get("type")
        project = result.get("project")
        project = project if isinstance(project, dict) else {}
        raw_shots = project.get("shots")
        shots = [shot for shot in raw_shots if isinstance(shot, dict)] if isinstance(raw_shots, list) else []
        text = ""
        if kind in {"cover_generate", "lab_image"}:
            url = next((result[key] for key in ("cover_image", "image_url", "url", "path") if result.get(key)), None)
            if url:
                return {"kind": "images", "urls": [url]}
        elif kind == "images":
            operation = row.get("operation")
            urls = []
            for shot in shots:
                if operation and operation != "batch" and shot.get("id") != operation:
                    continue
                url = shot.get("image_url") or shot.get("image_path")
                if url:
                    urls.append(url)
                if (operation and operation != "batch") or len(urls) == 3:
                    break
            if urls:
                return {"kind": "images", "urls": urls}
        elif kind == "rewrite":
            text = (result.get("copy_candidate") or {}).get("after") or result.get("text")
        elif kind == "intake":
            text = ((result.get("intake_info") or {}).get("pending_transcript")
                    or project.get("original_text") or project.get("source_text"))
        elif kind == "cover_extract":
            text = " · ".join(str(value) for value in (
                result.get("main_title") or result.get("title"), result.get("subtitle"),
                result.get("scene") or result.get("visual_prompt"),
            ) if value)
        elif kind == "video_titles":
            titles = result.get("titles")
            if isinstance(titles, list):
                text = " / ".join(str(title) for title in titles[:3])
        elif kind == "split":
            candidates = (result.get("split_candidate") or {}).get("shots")
            if not isinstance(candidates, list):
                candidates = shots
            text = " / ".join(str(value) for shot in candidates[:2]
                              if isinstance(shot, dict) and (value := shot.get("text") or shot.get("narration")))
        elif kind == "prompts":
            text = next((value for shot in shots if (value := shot.get("image_prompt") or shot.get("prompt"))), "")
        elif kind == "whisper_transcribe":
            text = " ".join(str(cue.get("text") or "") for cue in (result.get("cues") or [])[:4])
        text = str(text or "").strip()
        return {"kind": "text", "text": text} if text else None

    def _historical_cache_hits(self, active_ids):
        summaries = {}
        with self._journal_summary_lock:
            try:
                with os.scandir(self._journal_dir) as entries:
                    for entry in entries:
                        if not entry.name.endswith(".json"):
                            continue
                        task_id = entry.name[:-5]
                        if task_id in active_ids:
                            continue
                        try:
                            stat = entry.stat()
                        except OSError:
                            continue
                        version = (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                        saved = self._journal_summaries.get(task_id)
                        if saved is not None and saved[0] == version:
                            summaries[task_id] = saved
                            continue
                        record = self._read_record(task_id) or {}
                        hits = record.get("cache_hits")
                        summaries[task_id] = (
                            version,
                            {"id": task_id, "project_id": record.get("project_id"), "cache_hits": hits}
                            if isinstance(hits, list) and hits else None,
                        )
            except FileNotFoundError:
                pass
            self._journal_summaries = summaries
        return (entry[1] for entry in summaries.values())

    def cache_hits_since(self, cutoff: str) -> Iterator[tuple[str, str | None, int, dict[str, Any]]]:
        with self._lock:
            live = {
                tid: {"id": tid, "project_id": task["project_id"], "cache_hits": copy.deepcopy(task.get("cache_hits"))}
                for tid, task in self._tasks.items()
            }
        historical = self._historical_cache_hits(live)
        for task in chain(live.values(), historical):
            if task is None or not isinstance(hits := task.get("cache_hits"), list):
                continue
            for index, hit in enumerate(hits):
                created = hit.get("created") if isinstance(hit, dict) else None
                if isinstance(created, str) and created >= cutoff:
                    yield task["id"], task.get("project_id"), index, hit

    def active_for_project(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [copy.deepcopy(record) for record in self._tasks.copy().values()
                    if record["project_id"] == project_id and record["status"] in ACTIVE_TASK_STATUSES]

    def has_active(self) -> bool:
        with self._lock:
            return any(record["status"] in {"queued", "running", "cancelling"} for record in self._tasks.values())

    def project_busy(self, project_id: str) -> bool:
        return any(record["project_id"] == project_id and record["status"] in ACTIVE_TASK_STATUSES
                   for record in self._tasks.copy().values())

    def cancel(self, tid: str) -> dict[str, Any] | None:
        with self._lock:
            rec = self._tasks.get(tid)
            if not rec:
                return self._read_record(tid)
            token = self._tokens.get(tid)
            if token:
                token.cancel()
            if rec["status"] == "queued":
                self._pending.pop(tid)
                self._tokens.pop(tid, None)
                self._durable_checks.pop(tid, None)
                rec.update(status="cancelled", message="已取消排队", updated=now())
                self._persist_progress(rec)
                self._start_ready()
            elif rec["status"] == "running":
                rec["status"] = "cancelling"
                rec["message"] = "正在等待任务安全停止"
                rec["updated"] = now()
                self._persist_progress(rec)
            return copy.deepcopy(rec)


tasks = TaskManager(store.root / "studio-tasks")
