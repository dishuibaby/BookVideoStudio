"""Copy library & versioning routes backed by indexed SQLite CopyLibraryStore."""
from __future__ import annotations

import copy
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Body, HTTPException

import core_bridge as bridge
import recreation_metrics
import studio_copy_library as copy_library
from app.core import Project, digest, now, uid
from app.speech_safety import extract_pronunciation_map


def create_copy_library_router(d: SimpleNamespace) -> APIRouter:
    router = APIRouter()
    store = d.store
    tasks = d.tasks

    def _copy_relation(project_id: str):
        return copy_library.linked_state(store.setting(f"{copy_library.LINKS}:{project_id}", {}))

    def _copy_version_or_404(document_id: str, version_id: str):
        for entry in d.copy_versions(document_id):
            if entry["id"] == version_id:
                return entry
        raise HTTPException(status_code=404, detail="文案版本不存在")

    def _require_copy_update(project: Project, payload: dict[str, Any]):
        if payload.get("updated") != project.updated:
            raise bridge.ProjectConflict()

    def _copy_revision(document, versions, name, *, review_project=None, cover_main_title="", cover_sub_title=""):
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
        metrics = recreation_metrics.analyze_recreation(document.original_text, working) if document.original_text.strip() else None
        entry = {
            "id": uid(), "number": len(versions) + 1, "name": name, "created": created_at, "updated": created_at,
            "original_text": document.original_text, "working_text": working,
            "cover_main_title": cm, "cover_sub_title": cs,
            "revision_hash": copy_library.compute_revision_hash(document.original_text, working, cm, cs),
            "wenpp": evidence, "has_wenpp": bool(evidence),
            "wenpp_stale": False, "review_stale": False,
            "natural": document.rewrite_report.get("mode") == "book_recreation"
            or reference.storyboard_mode == d.natural_paragraph_mode,
        }
        if metrics is not None:
            entry["metrics"] = metrics
        return entry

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
        latest_report = None
        for tid_key in ("task_id", "last_succeeded_task_id"):
            tid = str(progress.get(tid_key) or "")
            if not tid:
                continue
            rec = tasks.get(tid)
            if rec and rec.get("project_id") == document_id and rec.get("status") == "succeeded":
                raw = (rec.get("result") or {}).get("book_recreation")
                if isinstance(raw, dict):
                    latest_report = {**raw, "task_id": tid}
                    break
        if latest_report is None:
            persisted = store.setting(f"{copy_library.LATEST_REPORT}:{document_id}", None)
            if isinstance(persisted, dict):
                latest_report = dict(persisted)
        if progress.get("overall_status") == "running":
            running_tid = str(progress.get("task_id") or "")
            running_rec = tasks.get(running_tid) if running_tid else None
            if not running_rec or running_rec.get("status") not in ("queued", "running", "cancelling"):
                last_tid = str(progress.get("last_succeeded_task_id") or "")
                healed = copy_library.materialize_progress(
                    latest_report,
                    task_id=last_tid,
                    status="succeeded" if latest_report else "idle",
                    updated=now(),
                    last_succeeded_task_id=last_tid,
                )
                store.set_setting(f"{copy_library.PROGRESS}:{document_id}", healed)
                progress = healed
        return {
            "project": d.project_payload(document),
            "versions": [copy_library.revision_summary(entry) for entry in reversed(d.copy_versions(document_id))],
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
        return out

    @router.post("/api/copy-library/{document_id}/versions")
    def api_save_copy_version(document_id: str, payload: dict[str, Any] = Body(...)):
        document = d.copy_document_or_404(document_id)
        _require_copy_update(document, payload)
        name = payload.get("name")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise HTTPException(status_code=400, detail="请填写 1～40 字的版本名称")
        versions = d.copy_versions(document_id)
        entry = _copy_revision(
            document, versions, name.strip(),
            cover_main_title=payload.get("cover_main_title", ""),
            cover_sub_title=payload.get("cover_sub_title", ""),
        )
        if payload.get("reuse_latest") is True and versions and all(
            versions[-1].get(key) == entry[key] for key in ("original_text", "working_text", "wenpp", "natural")
        ) and versions[-1].get("cover_main_title", "") == entry["cover_main_title"] and versions[-1].get("cover_sub_title", "") == entry["cover_sub_title"]:
            return {"version": copy_library.revision_summary(versions[-1]), "project": d.project_payload(document)}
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
        entry["updated"] = now()
        entry["revision_hash"] = copy_library.compute_revision_hash(entry.get("original_text", ""), working, cm, cs)
        if text_changed:
            entry["wenpp_stale"] = True
            entry["review_stale"] = True
        src_for_metrics = entry.get("original_text", "") or document.original_text
        if src_for_metrics.strip():
            entry["metrics"] = recreation_metrics.analyze_recreation(src_for_metrics, working)
        new_versions = list(versions)
        new_versions[target_idx] = entry
        document._pending_studio_settings = {copy_library.VERSIONS: new_versions}
        store.save(document, preserve_conflict=False)
        out = {key: value for key, value in entry.items() if key != "wenpp"}
        return {"version": out, "summary": copy_library.revision_summary(entry), "project": d.project_payload(document)}

    def _set_copy_relation(project: Project, relation: dict[str, Any], document_id: str):
        if document_id not in relation["documents"]:
            relation["documents"].append(document_id)
        project._pending_studio_settings = {copy_library.LINKS: relation}

    @router.post("/api/projects/{pid}/copy-library/send")
    def api_send_copy_to_library(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        _require_copy_update(project, payload)
        relation = _copy_relation(pid)
        documents = relation["documents"]
        new_document = payload.get("new_document") is True
        carry_current = payload.get("carry_current") is True and not new_document
        if documents and not new_document:
            active = relation["active"] or {}
            document_id = active.get("document_id") or documents[-1]
            associated = d.copy_document_or_404(document_id)
            if not carry_current or (associated.original_text, associated.working_text) == (project.original_text, project.working_text):
                return {"document_id": document_id}
            # 1 project = 1 document: append a new version instead of spawning duplicate documents.
            versions = list(store.setting(f"{copy_library.VERSIONS}:{document_id}", None) or [])
            associated.original_text = project.original_text
            associated.working_text = project.working_text
            if project.book_name and not associated.book_name:
                associated.book_name = project.book_name
            if associated.working_text.strip():
                archived = _copy_revision(associated, versions, "项目送审稿", review_project=project)
                versions.insert(0, archived)
                associated._pending_studio_settings = {copy_library.VERSIONS: versions}
            store.save(associated, preserve_conflict=False)
            return {"document_id": document_id, "project": d.project_payload(project)}
        snapshot = [pid, project.original_text, project.working_text]
        if carry_current and documents:
            snapshot.append(documents[-1])
        suffix = digest(snapshot)[:32] if new_document else pid
        document_id = "copy-" + suffix
        try:
            store.load(document_id)
        except ValueError:
            document = Project(
                id=document_id, title=project.title, book_name=project.book_name, person_name=project.person_name,
                category=project.category, original_text=project.original_text, working_text=project.working_text,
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
            if document.working_text.strip():
                archived = _copy_revision(document, [], "项目送审稿", review_project=project)
                document._pending_studio_settings[copy_library.VERSIONS] = [archived]
                if archived["wenpp"]:
                    document._pending_studio_settings["studio_wenpp_check"] = archived["wenpp"]
            store.save(document, preserve_conflict=False)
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

    @router.post("/api/projects/{pid}/copy-library/adopt")
    def api_adopt_copy_version(pid: str, payload: dict[str, Any] = Body(...)):
        project = d.production_project_or_404(pid)
        _require_copy_update(project, payload)
        document = d.copy_document_or_404(payload.get("document_id"))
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
        relation["active"] = {"document_id": document.id, "version_id": revision["id"],
                              "snapshot_hash": digest([source, working]), **copy_library.revision_summary(revision)}
        _set_copy_relation(project, relation, document.id)
        if changed:
            project.original_text = source
            project.working_text = working
            merged_pmap = {
                **(getattr(project, "pronunciation_map", None) or {}),
                **(getattr(document, "pronunciation_map", None) or {}),
            }
            persisted_report = store.setting(f"{copy_library.LATEST_REPORT}:{document.id}", None)
            voice_notes = (
                (persisted_report.get("draft") or {}).get("voice_notes")
                if isinstance(persisted_report, dict)
                else None
            )
            project.pronunciation_map = extract_pronunciation_map(voice_notes, working, merged_pmap)
            project._pending_studio_settings["studio_copy_review"] = {}
            project.rewrite_report = {"mode": "book_recreation" if revision["natural"] else "copy_library",
                                      "document_id": document.id, "version_id": revision["id"]}
            project.rewrite_input_hash = digest(source)
            project.rewrite_output_hash = digest(working)
        if payload.get("apply_cover_titles", True) is True:
            doc_info = document.intake_info if isinstance(document.intake_info, dict) else {}
            cm = str(revision.get("cover_main_title") or doc_info.get("cover_main_title") or "").strip()
            cs = str(revision.get("cover_sub_title") or doc_info.get("cover_sub_title") or "").strip()
            copy_library.apply_cover_titles_to_project(
                store, project, cm, cs, working_text=working, digest_fn=digest,
            )
        evidence = revision["wenpp"]
        matching = evidence and d.wenpp_state_for_project(project, evidence).get("stale") is False
        if matching or changed:
            project._pending_studio_settings["studio_wenpp_check"] = evidence if matching else {}
        store.save(project, preserve_conflict=False)
        return {"project": d.project_payload(project), "relation": relation}

    return router
