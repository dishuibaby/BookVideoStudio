"""Independent manuscript identities, version normalization, and progress summaries."""

import hashlib
import json
import re
from typing import Any


DOCUMENT_PREFIX = "studio_copy_document:"
VERSIONS = "studio_copy_versions"
LINKS = "studio_copy_links"
PROGRESS = "studio_copy_progress"
LATEST_REPORT = "studio_copy_latest_report"
META = "studio_copy_meta"

PLAIN_STATUS_LABELS = {
    "idle": "待开始",
    "running": "生成中…",
    "draft": "待复查",
    "blocked": "有风险待改",
    "ready": "已完成",
}


def is_copy_document(value):
    return isinstance(value, str) and re.fullmatch(r"copy-[a-f0-9]{32}", value) is not None


def linked_state(value):
    if not isinstance(value, dict):
        return {"documents": [], "active": None}
    documents = value.get("documents", [])
    active = value.get("active")
    return {
        "documents": [item for item in documents if is_copy_document(item)] if isinstance(documents, list) else [],
        "active": active if isinstance(active, dict) else None,
    }


def compute_revision_hash(original_text: str, working_text: str, cover_main_title: str = "", cover_sub_title: str = "",
                          video_description: str = "", video_tags: list[str] | None = None,
                          book_name: str = "", book_author: str = "") -> str:
    content = [str(original_text or ""), str(working_text or ""), str(cover_main_title or ""), str(cover_sub_title or "")]
    if video_description or video_tags:
        content.extend((video_description or "", video_tags or []))
    if book_name or book_author:
        content.append({"book_name": book_name, "book_author": book_author})
    payload = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def revision_hash_for(entry: dict[str, Any]) -> str:
    if entry.get("revision_hash"):
        return str(entry["revision_hash"])
    return compute_revision_hash(
        entry.get("original_text", ""),
        entry.get("working_text", ""),
        entry.get("cover_main_title", ""),
        entry.get("cover_sub_title", ""),
        entry.get("video_description", ""),
        entry.get("video_tags", []),
        entry.get("book_name", ""),
        entry.get("book_author", ""),
    )


def revision_summary(entry: dict[str, Any]) -> dict[str, Any]:
    summary = {key: entry[key] for key in ("id", "number", "name", "created")}
    summary["revision_hash"] = revision_hash_for(entry)
    summary["updated"] = entry.get("updated") or entry.get("created")
    summary["cover_main_title"] = entry.get("cover_main_title", "")
    summary["cover_sub_title"] = entry.get("cover_sub_title", "")
    summary["review_stale"] = bool(entry.get("review_stale", False))
    summary["wenpp_stale"] = bool(entry.get("wenpp_stale", False))
    if isinstance(entry.get("metrics"), dict):
        summary["metrics"] = entry["metrics"]
    return summary


def default_progress() -> dict[str, Any]:
    return {
        "overall_status": "idle",
        "overall_label": PLAIN_STATUS_LABELS["idle"],
        "task_id": "",
        "last_succeeded_task_id": "",
        "updated": "",
        "steps": {
            "1": "pending",
            "2": "pending",
            "3": "pending",
            "4": "pending",
            "5": "pending",
            "6": "pending",
        },
    }


def materialize_progress(
    report: dict[str, Any] | None,
    *,
    task_id: str = "",
    status: str = "succeeded",
    adopted: bool = False,
    updated: str = "",
    stale_from_step: int | None = None,
    last_succeeded_task_id: str = "",
) -> dict[str, Any]:
    """Compute compact 6-step progress summary from a recreation report."""
    steps = {str(i): "pending" for i in range(1, 7)}
    overall = "idle"

    if status in ("queued", "running", "cancelling"):
        overall = "running"
    elif report:
        has_source_review = bool(report.get("source_review"))
        has_analysis = bool(report.get("analysis"))
        has_outline = bool(report.get("outline"))
        has_draft = bool(report.get("draft"))
        draft_review = report.get("draft_review")
        if has_source_review:
            steps["1"] = "done"
        if has_analysis:
            steps["2"] = "done"
        elif has_outline or has_draft:
            steps["2"] = "skipped"
        if has_outline:
            steps["3"] = "done"
        if has_draft:
            steps["4"] = "done"
        if draft_review:
            if draft_review.get("blocked"):
                steps["5"] = "blocked"
                overall = "blocked"
            else:
                steps["5"] = "done"
                steps["6"] = "done"
                overall = "ready"
        elif has_draft:
            overall = "draft"
        elif has_outline or has_source_review or has_analysis or report.get("iteration_diagnosis"):
            if report.get("mode") in ("diagnose", "iterate") and (report.get("analysis") or report.get("iteration_diagnosis")):
                overall = "ready"
            else:
                overall = "running" if status in ("queued", "running") else "idle"

    if adopted and steps["6"] == "done":
        overall = "ready"

    if stale_from_step is not None:
        for i in range(max(1, stale_from_step), 7):
            if steps[str(i)] in ("done", "blocked"):
                steps[str(i)] = "stale"
        if overall == "ready":
            overall = "idle"

    resolved_last_succeeded = task_id if (status == "succeeded" and task_id) else str(last_succeeded_task_id or "")
    return {
        "overall_status": overall,
        "overall_label": PLAIN_STATUS_LABELS.get(overall, "待开始"),
        "task_id": task_id,
        "last_succeeded_task_id": resolved_last_succeeded,
        "updated": updated,
        "steps": steps,
    }


def group_documents(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    """Use current associations for display without changing cost attribution to the origin."""
    project_groups_map: dict[str, dict[str, Any]] = {}
    standalone: list[dict[str, Any]] = []
    for doc in documents:
        origin_id = str(doc.get("linked_project_id", doc.get("origin_project_id")) or "").strip()
        if not origin_id:
            standalone.append(doc)
            continue
        group = project_groups_map.get(origin_id)
        if not group:
            group = {
                "project_id": origin_id,
                "project_title": str(doc.get("linked_project_title") or doc.get("origin_project_title") or "关联项目"),
                "documents": [],
                "overall_status": "idle",
                "overall_label": PLAIN_STATUS_LABELS["idle"],
            }
            project_groups_map[origin_id] = group
        group["documents"].append(doc)

    # Compute group-level overall status from the most recent document in that group
    for group in project_groups_map.values():
        latest = group["documents"][0] if group["documents"] else {}
        prog = latest.get("progress") or default_progress()
        group["overall_status"] = prog.get("overall_status", "idle")
        group["overall_label"] = prog.get("overall_label", PLAIN_STATUS_LABELS["idle"])

    return {
        "project_groups": list(project_groups_map.values()),
        "standalone": standalone,
    }


def apply_cover_titles_to_project(
    store: Any,
    project: Any,
    main_title: Any = "",
    sub_title: Any = "",
    *,
    replace_subtitle: bool = False,
    visual_prompt: Any = "",
    replace_visual_prompt: bool = False,
) -> bool:
    """Sync cover main/sub titles and visual_prompt into project intake_info, main title, and studio_cover_draft."""
    cm = str(main_title or "").strip()[:40]
    cs = str(sub_title or "").strip()[:60]
    vp = str(visual_prompt or "").strip()[:500]
    if not cm and not cs and not vp and not replace_subtitle and not replace_visual_prompt:
        return False

    info = dict(project.intake_info) if isinstance(getattr(project, "intake_info", None), dict) else {}
    if cm:
        info["cover_main_title"] = cm
    if cs or replace_subtitle:
        info["cover_sub_title"] = cs
    if vp or replace_visual_prompt:
        info["cover_visual_prompt"] = vp
    project.intake_info = info

    if cm:
        project.cover_title = cm

    existing_draft = store.setting(f"studio_cover_draft:{project.id}", {})
    next_draft = dict(existing_draft) if isinstance(existing_draft, dict) else {}
    if cm:
        next_draft["main_title"] = cm
    if cs or replace_subtitle:
        next_draft["subtitle"] = cs
    if vp or replace_visual_prompt:
        next_draft["visual_prompt"] = vp
    project._pending_studio_settings = {
        **getattr(project, "_pending_studio_settings", {}),
        "studio_cover_draft": next_draft,
    }
    return True
