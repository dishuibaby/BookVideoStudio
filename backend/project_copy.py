from __future__ import annotations

import shutil
from pathlib import Path

from app.core import Project, digest, uid
from app.media import managed_copy
from app.paragraph_storyboard import ECONOMY_MODE, lock_paragraph_budget
from project_validation import parse_project_snapshot, require_valid_project


def import_project_copy(store, manifest: Path) -> Project:
    manifest = manifest.resolve()
    if manifest.is_dir():
        manifest = manifest / "project.json"
    if manifest.name != "project.json" or not manifest.is_file():
        raise ValueError("请选择旧项目目录或其中的 project.json")
    source = manifest.parent
    project = Project.from_dict(parse_project_snapshot(manifest.read_text(encoding="utf-8-sig")))
    old_id = str(project.id)
    project.id = uid()
    project.title += "（副本）"
    project.exports = []
    project.intake_info = {}
    project.revision = 0
    project.reviewed_revision = -1
    project.auto_title = False

    def resolve_asset(value: str) -> Path:
        path = Path(value)
        candidates = [path] if path.is_absolute() else [source / path]
        if old_id in path.parts:
            position = path.parts.index(old_id)
            candidates.append(source.joinpath(*path.parts[position + 1 :]))
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved.is_relative_to(source) and resolved.is_file():
                return resolved
        raise ValueError(f"项目目录中缺少素材：{path.name}。请提供包含素材的完整项目目录")

    for shot in project.shots:
        for field in ("image_history", "audio_history"):
            valid_entries = [item for item in getattr(shot, field) if isinstance(item, dict) and item.get("path")]
            setattr(shot, field, valid_entries)
        shot.image_candidate = {}

    required_assets = []
    for shot in project.shots:
        for field, folder, kind in (("image", "images", "image"), ("audio", "audio", "audio"), ("reference", "source", "image")):
            if value := getattr(shot, field):
                required_assets.append((shot, field, folder, kind, resolve_asset(value)))
    if project.bgm:
        required_assets.append((project, "bgm", "audio", "audio", resolve_asset(project.bgm)))

    exact_text = "".join(shot.text for shot in project.shots).strip() == project.working_text.strip()
    if project.split_mode == "paragraph" and project.storyboard_mode == "paragraph" and exact_text:
        lock_paragraph_budget(project)
        budget = project.paragraph_budget
        if budget["minimum"] <= len(project.shots) <= budget["maximum"]:
            project.storyboard_mode = ECONOMY_MODE
            project.storyboard_text_hash = digest(project.working_text)
    # Provider IDs from another installation do not select a new paid service.
    project.image_profile_id = project.tts_profile_id = ""
    require_valid_project(project)

    destination = store.project_dir(project)
    for owner, field, folder, kind, asset in required_assets:
        setattr(owner, field, managed_copy(asset, destination / folder, kind=kind))

    for shot in project.shots:
        for kind, folder in (("image", "images"), ("audio", "audio")):
            history = []
            for item in getattr(shot, f"{kind}_history"):
                try:
                    asset = resolve_asset(item["path"])
                    entry = {**item, "path": managed_copy(asset, destination / folder, kind=kind)}
                except ValueError:
                    continue
                history.append(entry)
            setattr(shot, f"{kind}_history", history)
    cover = source / "cover" / "cover.png"
    if cover.is_file() and cover.resolve().is_relative_to(source):
        target = destination / "cover" / "cover.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(cover, target)

    store.save(project)
    return project
