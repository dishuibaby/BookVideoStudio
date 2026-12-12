"""Dedicated SQLite tables & FTS5 search index for the copy library.

Uses additive schema versioning (`PRAGMA user_version`) and lossless one-time
import from legacy `settings` keys so rollback never loses user data.
"""
from __future__ import annotations

from contextlib import closing
import json
import sqlite3
from typing import Any, Callable

import studio_copy_library as copy_library

SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS copy_documents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    book_name TEXT DEFAULT '',
    origin_project_id TEXT DEFAULT '',
    origin_project_title TEXT DEFAULT '',
    overall_status TEXT DEFAULT 'idle',
    updated TEXT NOT NULL,
    progress_json TEXT NOT NULL,
    meta_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_copy_documents_updated
    ON copy_documents(updated DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_copy_documents_origin
    ON copy_documents(origin_project_id);

CREATE TABLE IF NOT EXISTS copy_versions (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    number INTEGER NOT NULL,
    name TEXT NOT NULL,
    revision_hash TEXT NOT NULL,
    cover_main_title TEXT DEFAULT '',
    cover_sub_title TEXT DEFAULT '',
    review_stale INTEGER DEFAULT 0,
    wenpp_stale INTEGER DEFAULT 0,
    created TEXT NOT NULL,
    updated TEXT NOT NULL,
    data_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_copy_versions_doc
    ON copy_versions(document_id, number);

CREATE VIRTUAL TABLE IF NOT EXISTS copy_documents_fts USING fts5(
    doc_id UNINDEXED,
    title,
    book_name,
    origin_project_title,
    tokenize='unicode61'
);
"""


def _fts_query(raw: str) -> str:
    tokens = [tok.replace('"', "") for tok in raw.strip().split() if tok.strip()]
    if not tokens:
        return ""
    return " ".join(f'"{tok}"*' for tok in tokens)


def _read_progress(raw: str) -> dict[str, Any]:
    try:
        progress = json.loads(raw)
    except (TypeError, ValueError):
        return copy_library.default_progress()
    return progress if isinstance(progress, dict) and progress else copy_library.default_progress()


class CopyLibraryStore:
    """Indexed SQLite store for copy documents, versions, and progress."""

    def __init__(self, connect_fn: Callable[[], sqlite3.Connection]) -> None:
        self._connect = connect_fn
        self.ensure_schema()

    def ensure_schema(self) -> None:
        with closing(self._connect()) as conn:
            conn.executescript(_DDL)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version < SCHEMA_VERSION:
                self._migrate_from_settings(conn)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            conn.commit()

    def _migrate_from_settings(self, conn: sqlite3.Connection) -> None:
        """Losslessly import existing copy documents/versions from `settings`."""
        doc_rows = conn.execute(
            "SELECT key, value FROM settings WHERE key GLOB ?",
            (copy_library.DOCUMENT_PREFIX + "copy-*",),
        ).fetchall()
        if not doc_rows:
            return

        doc_ids = [row["key"].removeprefix(copy_library.DOCUMENT_PREFIX) for row in doc_rows]
        meta_map: dict[str, dict[str, Any]] = {}
        prog_map: dict[str, dict[str, Any]] = {}
        ver_map: dict[str, list[dict[str, Any]]] = {}

        for row in conn.execute("SELECT key, value FROM settings WHERE key GLOB 'studio_copy_*'"):
            key, val = row["key"], row["value"]
            try:
                parsed = json.loads(val)
            except (TypeError, ValueError):
                continue
            if key.startswith(copy_library.META + ":"):
                meta_map[key.split(":", 1)[1]] = parsed if isinstance(parsed, dict) else {}
            elif key.startswith(copy_library.PROGRESS + ":"):
                prog_map[key.split(":", 1)[1]] = parsed if isinstance(parsed, dict) else {}
            elif key.startswith(copy_library.VERSIONS + ":"):
                ver_map[key.split(":", 1)[1]] = parsed if isinstance(parsed, list) else []

        for row, doc_id in zip(doc_rows, doc_ids):
            try:
                doc = json.loads(row["value"])
            except (TypeError, ValueError):
                continue
            if not isinstance(doc, dict):
                continue
            meta = meta_map.get(doc_id) or {}
            prog = prog_map.get(doc_id) or copy_library.default_progress()
            self._upsert_document_conn(
                conn,
                doc_id=doc_id,
                title=str(doc.get("title") or "未命名文案"),
                book_name=str(doc.get("book_name") or ""),
                updated=str(doc.get("updated") or ""),
                origin_project_id=str(meta.get("origin_project_id") or ""),
                origin_project_title=str(meta.get("origin_project_title") or ""),
                progress=prog,
                meta=meta,
            )
            for entry in ver_map.get(doc_id, []):
                if isinstance(entry, dict) and entry.get("id"):
                    self._upsert_version_conn(conn, doc_id, entry)

    def _upsert_document_conn(
        self,
        conn: sqlite3.Connection,
        *,
        doc_id: str,
        title: str,
        book_name: str,
        updated: str,
        origin_project_id: str | None = None,
        origin_project_title: str | None = None,
        progress: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        existing = conn.execute(
            "SELECT origin_project_id, origin_project_title, progress_json, meta_json FROM copy_documents WHERE id = ?",
            (doc_id,),
        ).fetchone()
        if existing:
            eff_origin_id = existing["origin_project_id"] if origin_project_id is None else origin_project_id
            eff_origin_title = existing["origin_project_title"] if origin_project_title is None else origin_project_title
            eff_prog = json.loads(existing["progress_json"]) if progress is None else progress
            eff_meta = json.loads(existing["meta_json"]) if meta is None else meta
        else:
            eff_origin_id = origin_project_id or ""
            eff_origin_title = origin_project_title or ""
            eff_prog = progress or copy_library.default_progress()
            eff_meta = meta or {}

        overall = str(eff_prog.get("overall_status") or "idle")
        conn.execute(
            """
            INSERT INTO copy_documents
                (id, title, book_name, origin_project_id, origin_project_title, overall_status, updated, progress_json, meta_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                book_name = excluded.book_name,
                origin_project_id = excluded.origin_project_id,
                origin_project_title = excluded.origin_project_title,
                overall_status = excluded.overall_status,
                updated = excluded.updated,
                progress_json = excluded.progress_json,
                meta_json = excluded.meta_json
            """,
            (
                doc_id,
                title,
                book_name,
                eff_origin_id,
                eff_origin_title,
                overall,
                updated,
                json.dumps(eff_prog, ensure_ascii=False),
                json.dumps(eff_meta, ensure_ascii=False),
            ),
        )
        conn.execute("DELETE FROM copy_documents_fts WHERE doc_id = ?", (doc_id,))
        conn.execute(
            "INSERT INTO copy_documents_fts(doc_id, title, book_name, origin_project_title) VALUES (?, ?, ?, ?)",
            (doc_id, title, book_name, eff_origin_title),
        )

    def _upsert_version_conn(self, conn: sqlite3.Connection, doc_id: str, entry: dict[str, Any]) -> None:
        rev_hash = copy_library.revision_hash_for(entry)
        conn.execute(
            """
            INSERT INTO copy_versions
                (id, document_id, number, name, revision_hash, cover_main_title, cover_sub_title,
                 review_stale, wenpp_stale, created, updated, data_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                number = excluded.number,
                name = excluded.name,
                revision_hash = excluded.revision_hash,
                cover_main_title = excluded.cover_main_title,
                cover_sub_title = excluded.cover_sub_title,
                review_stale = excluded.review_stale,
                wenpp_stale = excluded.wenpp_stale,
                updated = excluded.updated,
                data_json = excluded.data_json
            """,
            (
                str(entry["id"]),
                doc_id,
                int(entry.get("number") or 1),
                str(entry.get("name") or ""),
                rev_hash,
                str(entry.get("cover_main_title") or ""),
                str(entry.get("cover_sub_title") or ""),
                int(bool(entry.get("review_stale", False))),
                int(bool(entry.get("wenpp_stale", False))),
                str(entry.get("created") or ""),
                str(entry.get("updated") or entry.get("created") or ""),
                json.dumps(entry, ensure_ascii=False),
            ),
        )

    def upsert_document(
        self,
        doc_id: str,
        title: str,
        book_name: str,
        updated: str,
        *,
        origin_project_id: str | None = None,
        origin_project_title: str | None = None,
        progress: dict[str, Any] | None = None,
        meta: dict[str, Any] | None = None,
    ) -> None:
        with closing(self._connect()) as conn:
            self._upsert_document_conn(
                conn,
                doc_id=doc_id,
                title=title,
                book_name=book_name,
                updated=updated,
                origin_project_id=origin_project_id,
                origin_project_title=origin_project_title,
                progress=progress,
                meta=meta,
            )
            conn.commit()

    def set_progress(self, doc_id: str, progress: dict[str, Any]) -> None:
        overall = str(progress.get("overall_status") or "idle")
        with closing(self._connect()) as conn:
            conn.execute(
                "UPDATE copy_documents SET overall_status = ?, progress_json = ? WHERE id = ?",
                (overall, json.dumps(progress, ensure_ascii=False), doc_id),
            )
            conn.commit()

    def append_version(self, doc_id: str, entry: dict[str, Any]) -> None:
        with closing(self._connect()) as conn:
            self._upsert_version_conn(conn, doc_id, entry)
            conn.commit()

    def overwrite_version(self, doc_id: str, entry: dict[str, Any]) -> None:
        with closing(self._connect()) as conn:
            self._upsert_version_conn(conn, doc_id, entry)
            conn.commit()

    def archived_versions(self, doc_id: str) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT data_json FROM copy_versions WHERE document_id = ? ORDER BY number",
                (doc_id,),
            )
            return [json.loads(row["data_json"]) for row in rows]

    def linked_project_progress(self, project_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        if not project_ids:
            return {}
        with closing(self._connect()) as conn:
            rows = conn.execute("""
                SELECT project.value AS project_id, d.id, d.title,
                       COALESCE(live.value, d.progress_json) AS progress_json,
                       json_extract(relation.value, '$.active.document_id') = d.id AS adopted
                FROM json_each(?) AS project
                JOIN settings AS relation ON relation.key = ? || project.value
                JOIN json_each(relation.value, '$.documents') AS link
                JOIN copy_documents AS d ON d.id = link.value
                LEFT JOIN settings AS live ON live.key = ? || d.id
                ORDER BY adopted DESC, link.key
            """, (json.dumps(project_ids), copy_library.LINKS + ":", copy_library.PROGRESS + ":")).fetchall()
        by_project: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            by_project.setdefault(row["project_id"], []).append({
                "id": row["id"], "title": row["title"], "adopted": bool(row["adopted"]),
                "progress": _read_progress(row["progress_json"]),
            })
        return by_project

    def list_documents(self, query: str = "", limit: int = 500) -> list[dict[str, Any]]:
        q = str(query or "").strip()
        with closing(self._connect()) as conn:
            visible_versions = """
                SELECT v.* FROM copy_versions AS v
                LEFT JOIN settings AS hidden ON hidden.key = 'studio_copy_hidden_versions:' || v.document_id
                WHERE NOT EXISTS (SELECT 1 FROM json_each(hidden.value) AS entry WHERE entry.value = v.id)
            """
            if len(q) >= 2:
                fts_expr = _fts_query(q)
                rows = conn.execute(
                    f"""
                    WITH visible_versions AS ({visible_versions})
                    SELECT d.id, d.title, d.book_name, d.origin_project_id,
                           COALESCE(NULLIF(p.title, ''), d.origin_project_title) AS origin_project_title,
                           d.updated, COALESCE(live.value, d.progress_json) AS progress_json,
                           COUNT(v.id) AS version_count
                    FROM copy_documents_fts AS f
                    JOIN copy_documents AS d ON d.id = f.doc_id
                    LEFT JOIN projects AS p ON p.id = d.origin_project_id
                    LEFT JOIN settings AS live ON live.key = 'studio_copy_progress:' || d.id
                    LEFT JOIN visible_versions AS v ON v.document_id = d.id
                    WHERE copy_documents_fts MATCH ?
                    GROUP BY d.id
                    ORDER BY d.updated DESC, d.id DESC
                    LIMIT ?
                    """,
                    (fts_expr, limit),
                ).fetchall()
            elif len(q) == 1:
                like = f"%{q}%"
                rows = conn.execute(
                    f"""
                    WITH visible_versions AS ({visible_versions})
                    SELECT d.id, d.title, d.book_name, d.origin_project_id,
                           COALESCE(NULLIF(p.title, ''), d.origin_project_title) AS origin_project_title,
                           d.updated, COALESCE(live.value, d.progress_json) AS progress_json,
                           COUNT(v.id) AS version_count
                    FROM copy_documents AS d
                    LEFT JOIN projects AS p ON p.id = d.origin_project_id
                    LEFT JOIN settings AS live ON live.key = 'studio_copy_progress:' || d.id
                    LEFT JOIN visible_versions AS v ON v.document_id = d.id
                    WHERE d.title LIKE ? OR d.book_name LIKE ? OR d.origin_project_title LIKE ? OR p.title LIKE ?
                    GROUP BY d.id
                    ORDER BY d.updated DESC, d.id DESC
                    LIMIT ?
                    """,
                    (like, like, like, like, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    f"""
                    WITH visible_versions AS ({visible_versions})
                    SELECT d.id, d.title, d.book_name, d.origin_project_id,
                           COALESCE(NULLIF(p.title, ''), d.origin_project_title) AS origin_project_title,
                           d.updated, COALESCE(live.value, d.progress_json) AS progress_json,
                           COUNT(v.id) AS version_count
                    FROM copy_documents AS d
                    LEFT JOIN projects AS p ON p.id = d.origin_project_id
                    LEFT JOIN settings AS live ON live.key = 'studio_copy_progress:' || d.id
                    LEFT JOIN visible_versions AS v ON v.document_id = d.id
                    GROUP BY d.id
                    ORDER BY d.updated DESC, d.id DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()

            doc_ids = [r["id"] for r in rows]
            latest_map: dict[str, dict[str, Any]] = {}
            if doc_ids:
                placeholders = ",".join("?" for _ in doc_ids)
                v_rows = conn.execute(
                    f"""
                    WITH visible_versions AS ({visible_versions})
                    SELECT v.document_id, v.data_json
                    FROM visible_versions AS v
                    JOIN (
                        SELECT document_id, MAX(number) AS max_num
                        FROM visible_versions
                        WHERE document_id IN ({placeholders})
                        GROUP BY document_id
                    ) AS m ON m.document_id = v.document_id AND m.max_num = v.number
                    """,
                    doc_ids,
                ).fetchall()
                for vr in v_rows:
                    try:
                        latest_map[vr["document_id"]] = copy_library.revision_summary(json.loads(vr["data_json"]))
                    except (TypeError, ValueError):
                        continue

            items: list[dict[str, Any]] = []
            for r in rows:
                prog = _read_progress(r["progress_json"])
                items.append(
                    {
                        "id": r["id"],
                        "title": r["title"],
                        "book_name": r["book_name"],
                        "updated": r["updated"],
                        "version_count": int(r["version_count"] or 0),
                        "latest": latest_map.get(r["id"]),
                        "origin_project_id": r["origin_project_id"] or "",
                        "origin_project_title": r["origin_project_title"] or "",
                        "progress": prog,
                    }
                )
            return items
