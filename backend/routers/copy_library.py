"""Copy library & versioning routes backed by indexed SQLite CopyLibraryStore."""
from __future__ import annotations

import copy
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Body, HTTPException

import core_bridge as bridge
import recreation_metrics
import studio_copy_library as copy_library
import studio_copy_links as copy_links
from app import model_costs
from app.core import Project, digest, now, uid
from app.intake import video_reference
from studio_book_recreation import normalize_video_tags
from app.speech_safety import extract_pronunciation_map


def resolve_copy_progress(store, tasks, document_id, progress, *, include_report=False):
    task_id = str(progress.get("task_id") or "")
    last_id = str(progress.get("last_succeeded_task_id") or "")
    running = progress.get("overall_status") == "running"
    record = tasks.get(task_id) if running and task_id else None
    stale = running and not (
        record and record.get("project_id") == document_id
        and record.get("status") in bridge.ACTIVE_TASK_STATUSES
    )
    if not stale and not include_report:
        return progress, None

    report = store.setting(f"{copy_library.LATEST_REPORT}:{document_id}", None)
    if not isinstance(report, dict):
        report = None
        for tid in dict.fromkeys(filter(None, (task_id, last_id))):
            candidate = record if tid == task_id and record else tasks.get(tid)
            if candidate and candidate.get("project_id") == document_id and candidate.get("status") == "succeeded":
                body = (candidate.get("result") or {}).get("book_recreation")
                if isinstance(body, dict):
                    report = {**body, "task_id": tid}
                    break
    if stale:
        progress = copy_library.materialize_progress(report, task_id=str((report or {}).get("task_id") or last_id),
            status="succeeded" if report else "idle", updated=progress.get("updated") or "",
            last_succeeded_task_id=last_id)
    return progress, report


def create_copy_library_router(d: SimpleNamespace) -> APIRouter:
    router = APIRouter()
    store = d.store
    tasks = d.tasks

    def _copy_relation(project_id: str):
        return copy_library.linked_state(store.setting(f"{copy_library.LINKS}:{project_id}", {}))

    def visible_versions(document_id):
        current = versions_by_activity(d.copy_versions(document_id))
        excluded = {entry["id"] for entry in current}
        excluded.update(store.setting(f"studio_copy_hidden_versions:{document_id}", []))
        archived = [
            {**entry, "archived_copy": True} for entry in store.copy_store.archived_versions(document_id)
            if entry["id"] not in excluded
        ]
        return [*current, *versions_by_activity(archived)]

    def _copy_version_or_404(document_id: str, version_id: str):
        for entry in visible_versions(document_id):
            if entry["id"] == version_id:
                return entry
        raise HTTPException(status_code=404, detail="文案版本不存在")

    def _require_copy_update(project: Project, payload: dict[str, Any]):
        if payload.get("updated") != project.updated:
            raise bridge.ProjectConflict()

    def versions_by_activity(versions):
        return sorted(versions, key=lambda entry: (
            entry.get("updated") or entry.get("created") or "", entry.get("number") or 0,
        ), reverse=True)

    def matching_report(document_id, working, task_id="", *, history=False):
        body = working.replace("\r\n", "\n").strip()
        if not body:
            return None
        records = [tasks.get(task_id)] if task_id else []
        persisted = store.setting(f"{copy_library.LATEST_REPORT}:{document_id}", None)
        reports = [persisted] if isinstance(persisted, dict) else []
        if history:
            records.extend(tasks.get(row["id"]) for row in tasks.list_all(100, project_id=document_id, summary=True)
                           if row.get("type") == "book_recreation" and row.get("status") == "succeeded"
                           and row["id"] != task_id)
        for record in records:
            if record and record.get("project_id") == document_id and record.get("status") == "succeeded":
                report = (record.get("result") or {}).get("book_recreation")
                if isinstance(report, dict):
                    reports.append({**report, "task_id": record["id"]})
        for report in reports:
            for candidate in [report, *(report.get("variants") or []), *(report.get("episodes") or [])]:
                draft = candidate.get("draft") or {}
                paragraphs = draft.get("paragraphs") or []
                if any("\n\n".join([hook, *paragraphs]).replace("\r\n", "\n").strip() == body for hook in draft.get("hooks") or []):
                    return {**report, "draft": draft, "draft_review": candidate.get("draft_review")}
        return None

    def _copy_revision(
        document, versions, name, *,
        review_project=None, cover_main_title="", cover_sub_title="", cover_visual_prompt="",
    ):
        working = document.working_text
        if not working.strip():
            raise HTTPException(status_code=400, detail="请先填写要保存的工作稿")
        reference = review_project or document
        checked = d.wenpp_state_for_project(reference)
        evidence = {key: value for key, value in checked.items() if key not in {"stale", "evidence_url"}} if (
            checked.get("status") == "completed" and checked.get("stale") is False
        ) else {}
        created_at = now()
        cm = str(cover_main_title or "").strip()[:40]
        cs = str(cover_sub_title or "").strip()[:60]
        doc_info = document.intake_info if isinstance(document.intake_info, dict) else {}
        report = matching_report(document.id, working, document.rewrite_report.get("task_id", ""))
        if report is None and reference.id != document.id:
            report = matching_report(reference.id, working, reference.rewrite_report.get("task_id", ""))
        report_draft = (report.get("draft") or {}) if isinstance(report, dict) else {}
        report_scene = (report_draft.get("cover_scene") or "")
        report_voice = (report_draft.get("voice_script") or "")
        voice_script = str(getattr(document, "voice_script", "") or report_voice or "").strip()
        vp = str(cover_visual_prompt or report_scene or doc_info.get("cover_visual_prompt") or "").strip()[:500]
        description = str(reference.video_description or "").strip() or str(report_draft.get("video_description") or "").strip()
        tags = normalize_video_tags(reference.video_tags) or normalize_video_tags(report_draft.get("video_tags") or [])
        book_name = reference.book_name.strip()
        book_author = reference.book_author.strip()
        metrics = recreation_metrics.analyze_recreation(document.original_text, working) if document.original_text.strip() else None
        entry = {
            "id": uid(), "number": next_version_number(document.id, versions),
            "name": name, "created": created_at, "updated": created_at,
            "original_text": document.original_text, "working_text": working,
            "cover_main_title": cm, "cover_sub_title": cs,
            **({"cover_visual_prompt": vp} if vp else {}),
            **({"voice_script": voice_script} if voice_script else {}),
            "video_description": description, "video_tags": tags,
            "book_name": book_name, "book_author": book_author,
            "revision_hash": copy_library.compute_revision_hash(document.original_text, working, cm, cs, description, tags,
                                                               book_name, book_author),
            "wenpp": evidence, "has_wenpp": bool(evidence),
            "wenpp_stale": False, "review_stale": False,
            "natural": document.rewrite_report.get("mode") == "book_recreation"
            or reference.storyboard_mode == d.natural_paragraph_mode,
        }
        if metrics is not None:
            entry["metrics"] = metrics
        if report:
            entry["recreation_report"] = report
        return entry

    def next_version_number(document_id, versions):
        historical = store.copy_store.archived_versions(document_id)
        return max((item["number"] for item in [*versions, *historical]), default=0) + 1

    def version_summary(entry):
        summary = copy_library.revision_summary(entry)
        if entry.get("archived_copy"):
            summary["archived_copy"] = True
        return summary

    @router.get("/api/copy-library/association")
    def api_association_choices(anchor: str, q: str = "", current_only: bool = False):
        if current_only:
            if copy_library.is_copy_document(anchor):
                current = store.projects_linked_to_copy(anchor)
            else:
                ids = _copy_relation(anchor)["documents"]
                titles = store.project_titles(ids)
                current = [{"id": key, "title": titles.get(key, "历史关联（不可用）")} for key in ids]
            return {"current": current}
        with store.connect() as connection:
            connection.execute("BEGIN")
            return copy_links.choices(connection, anchor, q[:160])

    @router.put("/api/copy-library/association")
    def api_replace_association(payload: dict[str, Any] = Body(...)):
        anchor, target = payload.get("anchor"), payload.get("target")
        if not isinstance(anchor, str) or not anchor or not isinstance(target, str):
            raise HTTPException(400, "请选择要关联的项目或二创稿")
        copy_links.replace_link(store, anchor, target, payload.get("revision"))
        return {"ok": True}

    @router.get("/api/copy-library")
    def api_copy_library(project_id: str = "", q: str = ""):
        relation = None
        if project_id:
            project = d.production_project_or_404(project_id)
            relation = _copy_relation(project.id)
            if relation["active"]:
                relation["modified"] = relation["active"].get("snapshot_hash") != digest(
                    [project.original_text, project.working_text],
                )
        result = store.copy_store.list_documents(query=q)
        project_links = store.copy_project_links()
        document_ids = [item["id"] for item in result]
        refs = model_costs.transcription_refs(store, document_ids)
        costs = model_costs.CostSummaries(store, entity_ids=document_ids,
                                           transcription_refs=[ref for values in refs.values() for ref in values])
        for item in result:
            linked = project_links.get(item["id"], [])
            primary = next((p for p in linked if p["id"] == item["origin_project_id"]), linked[0] if linked else {})
            item["linked_project_id"] = primary.get("id", "")
            item["linked_project_title"] = primary.get("title", "")
            item["archived_project_count"] = sum(p["archived"] for p in linked)
            item["linked_project_count"] = len(linked)
            item["progress"], _ = resolve_copy_progress(store, tasks, item["id"], item["progress"])
            item["cost"] = costs.project(item["id"], transcription_refs=refs.get(item["id"], []))
        return {"documents": result, "groups": copy_library.group_documents(result), "relation": relation}

    @router.get("/api/copy-library/targets")
    def api_copy_library_targets():
        return {"projects": store.projects()}

    @router.post("/api/copy-library")
    def api_create_copy_document(payload: dict[str, Any] = Body(...)):
        title = payload.get("title")
        if not isinstance(title, str) or not 1 <= len(title.strip()) <= 80:
            raise HTTPException(status_code=400, detail="请填写 1～80 字的文案名称")
        project = Project(id="copy-" + uid(), title=title.strip())
        d.apply_project_updates(project, {key: payload[key] for key in ("book_name", "original_text") if key in payload})
        project._pending_studio_settings = {copy_library.PROGRESS: copy_library.default_progress()}
        store.save(project, preserve_conflict=False)
        return {"document_id": project.id}

    @router.get("/api/copy-library/{document_id}")
    def api_copy_document(document_id: str):
        document = d.copy_document_or_404(document_id)
        progress = store.setting(f"{copy_library.PROGRESS}:{document_id}", None) or copy_library.default_progress()
        progress, latest_report = resolve_copy_progress(store, tasks, document_id, progress, include_report=True)
        return {
            "project": d.project_payload(document),
            "versions": [version_summary(entry) for entry in visible_versions(document_id)],
            "projects": store.projects_linked_to_copy(document_id),
            "progress": progress,
            "latest_report": latest_report,
        }

    @router.get("/api/copy-library/{document_id}/versions/{version_id}")
    def api_copy_document_version(document_id: str, version_id: str):
        document = d.copy_document_or_404(document_id)
        entry = _copy_version_or_404(document.id, version_id)
        out = {key: value for key, value in entry.items() if key != "wenpp"}
        out["revision_hash"] = copy_library.revision_hash_for(entry)
        if not out.get("recreation_report"):
            out["recreation_report"] = matching_report(document_id, entry.get("working_text", ""), history=True)
        return out

    @router.post("/api/copy-library/{document_id}/versions")
    def api_save_copy_version(document_id: str, payload: dict[str, Any] = Body(...)):
        document = d.copy_document_or_404(document_id)
        _require_copy_update(document, payload)
        name = payload.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise HTTPException(status_code=400, detail="请填写 1～40 字的版本名称")
        versions = d.copy_versions(document_id)
        source_version_id = payload.get("source_version_id")
        if source_version_id:
            source = _copy_version_or_404(document_id, source_version_id)
            created_at = now()
            entry = {key: value for key, value in source.items() if key != "archived_copy"}
            entry.update(id=uid(), name=name.strip(), created=created_at, updated=created_at,
                         number=next_version_number(document_id, versions))
            if not entry.get("recreation_report"):
                entry["recreation_report"] = matching_report(document_id, source["working_text"], history=True)
        else:
            entry = _copy_revision(
                document, versions, name.strip(),
                cover_main_title=payload.get("cover_main_title", ""),
                cover_sub_title=payload.get("cover_sub_title", ""),
                cover_visual_prompt=payload.get("cover_visual_prompt", ""),
            )
        latest = next(iter(versions_by_activity(versions)), None)
        if payload.get("reuse_latest") is True and latest and all(
            latest.get(key) == entry[key] for key in ("original_text", "working_text", "wenpp", "natural")
        ) and copy_library.revision_hash_for(versions[-1]) == entry["revision_hash"]:
            return {"version": copy_library.revision_summary(latest), "project": d.project_payload(document)}
        document._pending_studio_settings = {copy_library.VERSIONS: [*versions, entry]}
        store.save(document, preserve_conflict=False)
        return {"version": copy_library.revision_summary(entry), "project": d.project_payload(document)}

    @router.put("/api/copy-library/{document_id}/versions/{version_id}")
    def api_overwrite_copy_version(document_id: str, version_id: str, payload: dict[str, Any] = Body(...)):
        document = d.copy_document_or_404(document_id)
        versions = d.copy_versions(document_id)
        target_idx = next((idx for idx, item in enumerate(versions) if item["id"] == version_id), None)
        if target_idx is None:
            raise HTTPException(status_code=404, detail="文案版本不存在")
        entry = dict(versions[target_idx])
        expected_hash = payload.get("revision_hash")
        current_hash = copy_library.revision_hash_for(entry)
        if expected_hash is not None and expected_hash != current_hash:
            raise HTTPException(status_code=409, detail="该版本已被其他窗口修改，请刷新后再保存")
        working = payload.get("working_text")
        if not isinstance(working, str) or not working.strip():
            raise HTTPException(status_code=400, detail="正文不能为空")
        cm = str(payload.get("cover_main_title", entry.get("cover_main_title", "")) or "").strip()[:40]
        cs = str(payload.get("cover_sub_title", entry.get("cover_sub_title", "")) or "").strip()[:60]
        text_changed = working != entry.get("working_text", "")
        entry["working_text"] = working
        entry["cover_main_title"] = cm
        entry["cover_sub_title"] = cs
        if isinstance(payload.get("cover_visual_prompt"), str):
            vp = payload["cover_visual_prompt"].strip()[:500]
            if vp:
                entry["cover_visual_prompt"] = vp
            else:
                entry.pop("cover_visual_prompt", None)
        if isinstance(payload.get("voice_script"), str):
            vs = payload["voice_script"].strip()
            if vs:
                entry["voice_script"] = vs
            else:
                entry.pop("voice_script", None)
        if isinstance(payload.get("video_description"), str):
            entry["video_description"] = payload["video_description"].strip()
        if isinstance(payload.get("video_tags"), list):
            entry["video_tags"] = normalize_video_tags(payload["video_tags"])
        for field in ("book_name", "book_author"):
            if isinstance(payload.get(field), str):
                entry[field] = payload[field].strip()
        entry["updated"] = now()
        entry["revision_hash"] = copy_library.compute_revision_hash(
            entry.get("original_text", ""), working, cm, cs, entry.get("video_description", ""), entry.get("video_tags", []),
            entry.get("book_name", ""), entry.get("book_author", ""),
        )
        if text_changed:
            entry["wenpp_stale"] = True
            entry["review_stale"] = True
            if not (isinstance(payload.get("voice_script"), str) and payload["voice_script"].strip()):
                entry.pop("voice_script", None)
        report = matching_report(document.id, working, document.rewrite_report.get("task_id", ""))
        if report:
            entry["recreation_report"] = report
            entry["review_stale"] = False
        src_for_metrics = entry.get("original_text", "") or document.original_text
        if src_for_metrics.strip():
            entry["metrics"] = recreation_metrics.analyze_recreation(src_for_metrics, working)
        new_versions = list(versions)
        new_versions[target_idx] = entry
        document._pending_studio_settings = {copy_library.VERSIONS: new_versions}
        store.save(document, preserve_conflict=False)
        out = {key: value for key, value in entry.items() if key != "wenpp"}
        return {"version": out, "summary": copy_library.revision_summary(entry), "project": d.project_payload(document)}

    @router.delete("/api/copy-library/{document_id}/versions/{version_id}")
    def api_delete_copy_version(document_id: str, version_id: str):
        document = d.copy_document_or_404(document_id)
        versions = d.copy_versions(document_id)
        next_versions = [item for item in versions if item.get("id") != version_id]
        _copy_version_or_404(document_id, version_id)
        hidden = store.setting(f"studio_copy_hidden_versions:{document_id}", [])
        document._pending_studio_settings = {
            copy_library.VERSIONS: next_versions,
            "studio_copy_hidden_versions": [*hidden, version_id],
        }
        store.save(document, preserve_conflict=False)
        return {
            "ok": True,
            "versions": [version_summary(entry) for entry in visible_versions(document_id)],
        }

    def _set_copy_relation(project: Project, relation: dict[str, Any], document_id: str):
        if document_id not in relation["documents"]:
            if relation["documents"] or store.projects_linked_to_copy(document_id):
                raise HTTPException(409, "已有其他关联，请先在标题栏切换关联，再确认采用")
            relation["documents"] = [document_id]
        project._pending_studio_settings = {copy_library.LINKS: relation}

    @router.post("/api/projects/{pid}/copy-library/send")
    def api_send_copy_to_library(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        _require_copy_update(project, payload)
        intake = project.intake_info or {}
        if (str(intake.get("pending_transcript") or "").strip() and intake.get("share_url") == project.source_url
                and not (project.original_text.strip() or project.working_text.strip() or project.shots)):
            raise HTTPException(status_code=409, detail="请先在视频制作的信息页确认应用转写文案")
        relation = _copy_relation(pid)
        documents = relation["documents"]
        new_document = payload.get("new_document") is True
        reference = video_reference(project.intake_info or {})
        cost_refs = model_costs.clean_refs(intake.get("transcription_cost_attempts"))
        if documents and not new_document:
            active = relation["active"] or {}
            requested_doc_id = str(payload.get("document_id") or "").strip()
            own_primary = f"copy-{pid}"
            if requested_doc_id in documents:
                document_id = requested_doc_id
            elif active.get("document_id") in documents:
                document_id = active["document_id"]
            elif own_primary in documents:
                document_id = own_primary
            else:
                document_id = documents[-1]
            associated = d.copy_document_or_404(document_id)
            reference_changed = bool(reference["description"] or reference["tags"]) and (
                associated.intake_info.get("source_video") != reference
            )
            proj_orig = project.original_text.strip()
            doc_orig = associated.original_text.strip()
            source_added = not doc_orig and bool(proj_orig)
            source_changed = bool(proj_orig) and bool(doc_orig) and proj_orig != doc_orig
            replace_source = payload.get("replace_source") is True
            if source_changed and not replace_source:
                if reference_changed:
                    associated.intake_info = {**associated.intake_info, "source_video": reference}
                    store.save(associated, preserve_conflict=False)
                return {
                    "document_id": document_id,
                    "project": d.project_payload(project),
                    "source_diff": {
                        "document_id": document_id,
                        "document_title": associated.title,
                        "project_chars": len(proj_orig),
                        "document_chars": len(doc_orig),
                        "project_preview": proj_orig[:100],
                        "document_preview": doc_orig[:100],
                    },
                }
            if reference_changed:
                associated.intake_info = {**associated.intake_info, "source_video": reference}
            if source_added or (source_changed and replace_source):
                associated.original_text = project.original_text
                associated.intake_info = {**associated.intake_info, "transcription_cost_attempts": cost_refs}
                associated.touch()
            if reference_changed or source_added or (source_changed and replace_source):
                store.save(associated, preserve_conflict=False)
            return {
                "document_id": document_id,
                "project": d.project_payload(project),
                "source_replaced": bool(source_changed and replace_source),
            }
        snapshot = [pid, project.original_text, project.working_text]
        suffix = digest(snapshot)[:32] if new_document else pid
        document_id = "copy-" + suffix
        try:
            store.load(document_id)
        except ValueError:
            document = Project(
                id=document_id, title=project.title, book_name=project.book_name, book_author=project.book_author,
                person_name=project.person_name,
                category=project.category, original_text=project.original_text, working_text=project.working_text,
                intake_info={"source_video": reference, "transcription_cost_attempts": cost_refs},
                rewrite_report=copy.deepcopy(project.rewrite_report),
            )
            document._pending_llm_model = store.project_llm_spec(pid)
            source_settings = store.read_settings(*(key + ":" + pid for key in ("studio_book_recreation", "studio_llm_models")))
            document._pending_studio_settings = {key.split(":", 1)[0]: value for key, value in source_settings.items()}
            document._pending_studio_settings[copy_library.META] = {
                "origin_project_id": pid,
                "origin_project_title": project.title,
            }
            document._pending_studio_settings[copy_library.PROGRESS] = copy_library.default_progress()
            checked = d.wenpp_state_for_project(project)
            if checked.get("status") == "completed" and checked.get("stale") is False:
                document._pending_studio_settings["studio_wenpp_check"] = {
                    key: value for key, value in checked.items() if key not in {"stale", "evidence_url"}
                }
            store.save(document, preserve_conflict=False)
        if not (new_document and documents):
            _set_copy_relation(project, relation, document_id)
            store.save(project, preserve_conflict=False)
        return {"document_id": document_id, "project": d.project_payload(project)}

    @router.post("/api/projects/{pid}/copy-library/link")
    def api_link_copy_document(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        _require_copy_update(project, payload)
        document = d.copy_document_or_404(payload.get("document_id"))
        relation = _copy_relation(pid)
        if document.id not in relation["documents"]:
            _set_copy_relation(project, relation, document.id)
            store.save(project, preserve_conflict=False)
        return {"project": d.project_payload(project), "relation": relation}

    @router.delete("/api/projects/{pid}/copy-library/link/{document_id}")
    def api_unlink_copy_document(pid: str, document_id: str):
        d.production_project_or_404(pid)
        key = f"{copy_library.LINKS}:{pid}"
        with store.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            relation = copy_library.linked_state(store.read_settings(key, connection=connection).get(key))
            relation["documents"] = [doc for doc in relation["documents"] if doc != document_id]
            if (relation.get("active") or {}).get("document_id") == document_id:
                relation["active"] = None
            store.write_settings({key: relation}, connection=connection)
        return {
            "ok": True,
            "relation": relation,
            "projects": store.projects_linked_to_copy(document_id),
        }

    @router.post("/api/projects/{pid}/copy-library/adopt")
    def api_adopt_copy_version(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        _require_copy_update(project, payload)
        document = d.copy_document_or_404(payload.get("document_id"))
        use_working_draft = payload.get("use_working_draft") is True
        if use_working_draft:
            if payload.get("document_updated") != document.updated:
                raise HTTPException(status_code=409, detail="当前工作稿已更新，请刷新后再采用")
            draft = replace(document, working_text=document.working_text if document.working_text.strip() else document.original_text)
            revision = _copy_revision(draft, [], "工作稿",
                cover_main_title=payload.get("cover_main_title", ""),
                cover_sub_title=payload.get("cover_sub_title", ""),
                cover_visual_prompt=payload.get("cover_visual_prompt", ""))
            revision["id"] = ""
        else:
            revision = _copy_version_or_404(document.id, payload.get("version_id"))
        expected_rev_hash = payload.get("revision_hash")
        if expected_rev_hash is not None and expected_rev_hash != copy_library.revision_hash_for(revision):
            raise HTTPException(status_code=409, detail="该版本已被覆盖更新，请刷新对比最新内容后再采用")
        relation = _copy_relation(pid)
        source = revision["original_text"] if payload.get("include_original") is True else project.original_text
        if payload.get("include_original") is True and not source.strip():
            raise HTTPException(status_code=400, detail="选中的版本没有原稿")
        working = revision["working_text"]
        changed = (source, working) != (project.original_text, project.working_text)
        adoption = {"name": "工作稿", "revision_hash": revision["revision_hash"]} if use_working_draft else copy_library.revision_summary(revision)
        relation["active"] = {"document_id": document.id, "version_id": revision["id"],
                              "snapshot_hash": digest([source, working]), **adoption}
        _set_copy_relation(project, relation, document.id)
        if changed:
            project.original_text = source
            project.working_text = working
            merged_pmap = {
                **(getattr(project, "pronunciation_map", None) or {}),
                **(getattr(document, "pronunciation_map", None) or {}),
            }
            persisted_report = None if revision.get("review_stale") else (
                revision.get("recreation_report") or matching_report(document.id, working, history=True)
            )
            voice_notes = (
                (persisted_report.get("draft") or {}).get("voice_notes")
                if isinstance(persisted_report, dict)
                else None
            )
            project.pronunciation_map = extract_pronunciation_map(voice_notes, working, merged_pmap)
            report_draft = (persisted_report.get("draft") or {}) if isinstance(persisted_report, dict) else {}
            report_voice = str(report_draft.get("voice_script") or "").strip()
            report_voice_hash = str(report_draft.get("voice_script_source_hash") or "").strip()
            if report_voice_hash and report_voice_hash != digest(working):
                report_voice = ""
            doc_voice = str(getattr(document, "voice_script", "") or "").strip() if document.working_text == working else ""
            synced_voice = str(payload.get("voice_script") or report_voice or doc_voice or "").strip()
            project.voice_script = synced_voice
            project._pending_studio_settings["studio_copy_review"] = {}
            project.rewrite_report = {"mode": "book_recreation" if revision["natural"] else "copy_library",
                                      "document_id": document.id, "version_id": revision["id"]}
            project.rewrite_input_hash = digest(source)
            project.rewrite_output_hash = digest(working)
        if payload.get("apply_cover_titles", True) is True:
            doc_info = document.intake_info if isinstance(document.intake_info, dict) else {}
            cm = str(revision.get("cover_main_title") or doc_info.get("cover_main_title") or "").strip()
            cs = str(revision.get("cover_sub_title") or doc_info.get("cover_sub_title") or "").strip()
            rev_report = revision.get("recreation_report") or matching_report(document.id, working, history=True)
            rev_scene = ((rev_report.get("draft") or {}).get("cover_scene") or "") if isinstance(rev_report, dict) else ""
            vp = str(
                payload.get("cover_visual_prompt")
                or revision.get("cover_visual_prompt")
                or doc_info.get("cover_visual_prompt")
                or rev_scene
                or ""
            ).strip()
            copy_library.apply_cover_titles_to_project(
                store, project, cm, cs, visual_prompt=vp,
            )
        evidence = revision["wenpp"]
        if revision.get("video_description"):
            project.video_description = str(revision["video_description"]).strip()
        if revision.get("video_tags"):
            project.video_tags = normalize_video_tags(revision["video_tags"])
        book_name = str(revision.get("book_name") or "").strip()
        book_author = str(revision.get("book_author") or "").strip()
        if book_name:
            project.book_name = project.book_name.strip() or book_name
            if project.book_name == book_name and book_author and not project.book_author.strip():
                project.book_author = book_author
        wenpp = d.wenpp_state_for_project(project, evidence) if evidence else {}
        matching = wenpp.get("stale") is False
        if matching or changed:
            project._pending_studio_settings["studio_wenpp_check"] = evidence if matching else {}
        strict_wenpp = d.copy_strict_wenpp_gate_enabled()
        if working.strip() and payload.get("auto_confirm") is True and (
            not strict_wenpp or d.wenpp_passed(wenpp)
        ):
            project._pending_studio_settings["studio_copy_review"] = {
                "hash": digest(working),
                "similarity": evidence.get("similarity") if matching else None,
                "confirmed": now(),
            }
        store.save(project, preserve_conflict=False)
        cover_draft = store.setting(f"studio_cover_draft:{pid}", {}) or {}
        needs_cover_prefetch = bool(
            working.strip() and not (isinstance(cover_draft, dict) and str(cover_draft.get("visual_prompt") or "").strip())
        )
        return {
            "project": d.project_payload(project),
            "relation": relation,
            "needs_cover_visual_prefetch": needs_cover_prefetch,
        }

    @router.post("/api/projects/{pid}/copy-library/sync-fields")
    def api_sync_copy_fields(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        document = d.copy_document_or_404(payload.get("document_id"))
        raw_fields = payload.get("fields")
        if not isinstance(raw_fields, list) or not raw_fields:
            raise HTTPException(status_code=400, detail="请至少选择一项要同步的内容")
        allowed = {
            "working_text", "voice_script", "cover_titles", "cover_scene",
            "video_publication", "book_info", "pronunciation_map",
        }
        fields = [str(f).strip() for f in raw_fields if str(f).strip() in allowed]
        if not fields:
            raise HTTPException(status_code=400, detail="请选择有效的同步内容")

        report = store.setting(f"{copy_library.LATEST_REPORT}:{document.id}", None)
        draft = report.get("draft") if isinstance(report, dict) and isinstance(report.get("draft"), dict) else {}
        doc_info = document.intake_info if isinstance(document.intake_info, dict) else {}
        synced: list[str] = []

        if "working_text" in fields:
            wt = str(payload.get("working_text") or document.working_text or document.original_text or "").strip()
            if not wt:
                raise HTTPException(status_code=400, detail="当前没有可同步的字幕正文")
            if wt != project.working_text and "voice_script" not in fields:
                project.voice_script = ""
            project.working_text = wt
            synced.append("working_text")

        if "voice_script" in fields:
            vs = str(
                payload.get("voice_script")
                or draft.get("voice_script")
                or getattr(document, "voice_script", "")
                or ""
            ).strip()
            if not vs:
                raise HTTPException(status_code=400, detail="当前没有可同步的配音文案，请先生成配音版")
            project.voice_script = vs
            synced.append("voice_script")

        if "cover_titles" in fields:
            cm = str(payload.get("cover_main_title") or doc_info.get("cover_main_title") or "").strip()
            cs = str(payload.get("cover_sub_title") or doc_info.get("cover_sub_title") or "").strip()
            if not cm and not cs:
                raise HTTPException(status_code=400, detail="当前没有可同步的封面标题")
            copy_library.apply_cover_titles_to_project(store, project, cm, cs, replace_subtitle=bool(cs))
            synced.append("cover_titles")

        if "cover_scene" in fields:
            vp = str(
                payload.get("cover_visual_prompt")
                or doc_info.get("cover_visual_prompt")
                or draft.get("cover_scene")
                or ""
            ).strip()
            if not vp:
                raise HTTPException(status_code=400, detail="当前没有可同步的封面画面描述")
            copy_library.apply_cover_titles_to_project(store, project, visual_prompt=vp, replace_visual_prompt=True)
            synced.append("cover_scene")

        if "video_publication" in fields:
            desc = str(payload.get("video_description") or draft.get("video_description") or document.video_description or "").strip()
            tags_in = payload.get("video_tags") if isinstance(payload.get("video_tags"), list) else (draft.get("video_tags") or document.video_tags or [])
            tags = normalize_video_tags(tags_in)
            if not desc and not tags:
                raise HTTPException(status_code=400, detail="当前没有可同步的发布简介或话题")
            if desc:
                project.video_description = desc
            if tags:
                project.video_tags = tags
            synced.append("video_publication")

        if "book_info" in fields:
            bn = str(payload.get("book_name") or document.book_name or "").strip()
            ba = str(payload.get("book_author") or document.book_author or "").strip()
            if not bn and not ba:
                raise HTTPException(status_code=400, detail="当前没有可同步的书名或作者")
            if bn:
                project.book_name = bn
            if ba:
                project.book_author = ba
            synced.append("book_info")

        if "pronunciation_map" in fields:
            notes = payload.get("voice_notes") if isinstance(payload.get("voice_notes"), list) else (draft.get("voice_notes") or [])
            ref_text = str(payload.get("working_text") or document.working_text or project.working_text or "").strip()
            merged = {
                **(getattr(project, "pronunciation_map", None) or {}),
                **(getattr(document, "pronunciation_map", None) or {}),
            }
            if merged.get("攥着") == "钻着":
                merged.pop("攥着", None)
            project.pronunciation_map = extract_pronunciation_map(notes, ref_text, merged)
            synced.append("pronunciation_map")

        project.touch()
        store.save(project, preserve_conflict=False)
        return {"project": d.project_payload(project), "synced_fields": synced}

    @router.delete("/api/copy-library/{document_id}")
    def api_delete_copy_document(document_id: str) -> dict[str, Any]:
        d.copy_document_or_404(document_id)
        if tasks.project_busy(document_id):
            raise bridge.TaskBusy("该文案还有任务在运行，请先等待完成")
        # Detach any linked video projects without touching their adopted working copy.
        for proj_id in store.list_ids():
            if copy_library.is_copy_document(proj_id):
                continue
            links_raw = store.setting(f"{copy_library.LINKS}:{proj_id}", None)
            if not isinstance(links_raw, dict):
                continue
            relation = copy_library.linked_state(links_raw)
            changed_link = False
            if document_id in relation["documents"]:
                relation["documents"] = [doc for doc in relation["documents"] if doc != document_id]
                changed_link = True
            if (relation.get("active") or {}).get("document_id") == document_id:
                relation["active"] = None
                changed_link = True
            if changed_link:
                store.set_setting(f"{copy_library.LINKS}:{proj_id}", relation)
        for prefix in (
            copy_library.VERSIONS,
            copy_library.META,
            copy_library.PROGRESS,
            copy_library.LATEST_REPORT,
            "studio_book_recreation",
            "studio_cover_draft",
            "studio_llm_models",
            "project_llm",
            "studio_wenpp_check",
            "studio_copy_document",
        ):
            store.set_setting(f"{prefix}:{document_id}", None)
        try:
            store.delete_project(document_id)
        except Exception:
            pass
        return {"deleted": document_id}

    return router
