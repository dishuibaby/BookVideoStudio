"""Match and replace video/manuscript links without adopting content."""
import json
import re
from difflib import SequenceMatcher

from fastapi import HTTPException

from app.core import digest
from studio_copy_library import DOCUMENT_PREFIX, LINKS, linked_state


def _links(conn):
    rows = conn.execute("""
        SELECT p.id, s.value FROM projects p JOIN settings s ON s.key = ? || p.id
        ORDER BY p.id
    """, (LINKS + ":",))
    return {row["id"]: linked_state(json.loads(row["value"])) for row in rows}


def _clean(text):
    return re.sub(r"[\W_]+", "", text or "").casefold()


def choices(conn, anchor, query):
    # Only return identifying fields. Reference excerpts are for local ranking.
    rows = conn.execute("""
        WITH items(id, body, origin) AS (
            SELECT id, data, '' FROM projects
            UNION ALL
            SELECT d.id, s.value, d.origin_project_id FROM copy_documents d
            JOIN settings s ON s.key = ? || d.id
        )
        SELECT id, origin, json_extract(body, '$.title') AS title,
               json_extract(body, '$.book_name') AS book,
               coalesce(json_extract(body, '$.created'), json_extract(body, '$.updated')) AS created,
               julianday(coalesce(json_extract(body, '$.created'), json_extract(body, '$.updated'))) AS day,
               substr(json_extract(body, '$.original_text'), 1, 300) AS sample
        FROM items WHERE json_valid(body)
    """, (DOCUMENT_PREFIX,))
    items = {row["id"]: row for row in rows}
    if anchor not in items:
        raise HTTPException(404, "项目或二创稿已不存在")
    links = _links(conn)
    linked = {}
    for pid, relation in links.items():
        for doc in relation["documents"]:
            linked.setdefault(pid, []).append(doc)
            linked.setdefault(doc, []).append(pid)
    ref = items[anchor]
    title, book, sample = map(_clean, (ref["title"], ref["book"], ref["sample"]))
    terms = query.casefold().split()
    current, candidates = [], []
    for key, row in items.items():
        if anchor.startswith("copy-") == key.startswith("copy-"):
            continue
        selected = key in linked.get(anchor, [])
        name = row["title"] or "未命名"
        text = f"{name} {row['book'] or ''} {key} {row['created'] or ''}".casefold()
        if not selected and not all(word in text for word in terms):
            continue
        days = abs(ref["day"] - row["day"]) if ref["day"] and row["day"] else 9999
        origin = ref["origin"] == key or row["origin"] == anchor
        same_source = len(sample) >= 20 and sample == _clean(row["sample"])
        same_book = bool(book and book == _clean(row["book"]))
        similarity = SequenceMatcher(None, title[:100], _clean(name)[:100]).ratio() if title else 0
        occupied = [
            f"{items[x]['title'] or '未命名'} · {x[-6:]}" if x in items else f"历史关联 · {x[-6:]}"
            for x in linked.get(key, []) if x != anchor
        ]
        score = (100 * origin + 90 * same_source + 45 * same_book + 55 * similarity
                 + 20 / (1 + days) - 12 * bool(occupied))
        if not selected and not terms and not (origin or same_source or same_book or similarity >= .48 or days <= 3):
            continue
        item = {"id": key, "title": name, "book": row["book"], "date": (row["created"] or "")[:10],
                "occupied": occupied}
        if selected:
            current.append(item)
        else:
            candidates.append((score, -days, key, item))
    for key in linked.get(anchor, []):
        if key not in items:
            current.append({"id": key, "title": "历史关联（不可用）", "date": "", "occupied": [], "unavailable": True})
    candidates.sort(reverse=True)
    return {"current": current, "options": [x[-1] for x in candidates[:5]],
            "more": len(candidates) > 5, "revision": digest(links)}


def replace_link(store, anchor, target, revision):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        links = _links(conn)
        if digest(links) != revision:
            raise HTTPException(409, "关联已变动，请重新打开下拉列表")
        pid, doc = (target, anchor) if anchor.startswith("copy-") else (anchor, target)
        if pid and not conn.execute("SELECT 1 FROM projects WHERE id=?", (pid,)).fetchone():
            raise HTTPException(404, "项目不存在")
        if doc and not conn.execute("SELECT 1 FROM copy_documents WHERE id=?", (doc,)).fetchone():
            raise HTTPException(404, "二创稿不存在")
        if pid:
            links.setdefault(pid, linked_state(None))
        changes = {}
        for owner, relation in links.items():
            if owner == pid:
                remaining = [doc] if doc else []
            elif doc in relation["documents"]:
                remaining = [key for key in relation["documents"] if key != doc]
            else:
                continue
            active = relation["active"]
            if active and active.get("document_id") not in remaining:
                active = None
            changes[f"{LINKS}:{owner}"] = {"documents": remaining, "active": active}
        store.write_settings(changes, connection=conn)
