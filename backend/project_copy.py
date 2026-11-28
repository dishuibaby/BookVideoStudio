from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

from app.core import Project, digest, uid
from app.media import managed_copy
from app.paragraph_storyboard import ECONOMY_MODE, lock_paragraph_budget


def import_project_copy(store, manifest: Path) -> Project:
    manifest = manifest.resolve()
    if manifest.is_dir():
        manifest = manifest / "project.json"
    if manifest.name != "project.json" or not manifest.is_file():
        raise ValueError("请选择旧项目目录或其中的 project.json")
    source = manifest.parent
    project = Project.from_dict(json.loads(manifest.read_text(encoding="utf-8-sig")))
    old_id = str(project.id)
    project.id = uid()
    project.title += "（副本）"
    project.exports = []
    project.intake_info = {}
    project.revision = 0
    project.reviewed_revision = -1
    project.auto_title = False
    destination = store.project_dir(project)

    def copy_asset(value: str, folder: str, kind: str) -> str:
        path = Path(value)
        candidates = [path] if path.is_absolute() else [source / path]
        if old_id in path.parts:
            position = path.parts.index(old_id)
            candidates.append(source.joinpath(*path.parts[position + 1 :]))
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved.is_relative_to(source) and resolved.is_file():
                return managed_copy(resolved, destination / folder, kind=kind)
        raise ValueError(f"项目目录中缺少素材：{path.name}。请提供包含素材的完整项目目录")

    for shot in project.shots:
        for field, folder, kind in (("image", "images", "image"), ("audio", "audio", "audio"), ("reference", "source", "image")):
            value = getattr(shot, field)
            if value:
                setattr(shot, field, copy_asset(value, folder, kind))
        for kind, folder in (("image", "images"), ("audio", "audio")):
            history = []
            for item in getattr(shot, f"{kind}_history"):
                if not isinstance(item, dict) or not item.get("path"):
                    continue
                try:
                    entry = {**copy.deepcopy(item), "path": copy_asset(item["path"], folder, kind)}
                except ValueError:
                    continue
                history.append(entry)
            setattr(shot, f"{kind}_history", history)
        shot.image_candidate = {}
    if project.bgm:
        project.bgm = copy_asset(project.bgm, "audio", "audio")
    cover = source / "cover" / "cover.png"
    if cover.is_file() and cover.resolve().is_relative_to(source):
        target = destination / "cover" / "cover.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cover, target)

    exact_text = "".join(shot.text for shot in project.shots).strip() == project.working_text.strip()
    if project.split_mode == "paragraph" and project.storyboard_mode == "paragraph" and exact_text:
        lock_paragraph_budget(project)
        budget = project.paragraph_budget
        if budget["minimum"] <= len(project.shots) <= budget["maximum"]:
            project.storyboard_mode = ECONOMY_MODE
            project.storyboard_text_hash = digest(project.working_text)
    # Provider IDs from another installation do not select a new paid service.
    project.image_profile_id = project.tts_profile_id = ""
    store.save(project)
    return project
