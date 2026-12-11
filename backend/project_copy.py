from __future__ import annotations

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from app.core import Project, digest, uid
from app.media import managed_copy
from app.paragraph_storyboard import ECONOMY_MODE, lock_paragraph_budget
from project_validation import require_valid_project


def import_project_copy(store, manifest: Path) -> Project:
    if manifest.name != "project.json" and not manifest.is_dir():
        raise ValueError("请选择旧项目目录或其中的 project.json")
    source = (manifest.parent if manifest.name == "project.json" else manifest).resolve()
    project = Project.from_dict(store.read_copy_snapshot(source / "project.json"))
    old_id = str(project.id)
    project.id = uid()
    project.title += "（副本）"
    project.exports = []
    project.intake_info = {}
    project.parent_project_id = ""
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

    workspace = store.import_workspace()
    destination = workspace.parent / project.id
    with TemporaryDirectory(prefix="copy-", dir=workspace, ignore_cleanup_errors=True) as temp:
        staged = Path(temp) / "assets"
        staged.mkdir()

        def copy_asset(asset: Path, folder: str, kind: str) -> str:
            copied = Path(managed_copy(asset, staged / folder, kind=kind))
            return str(destination / copied.relative_to(staged))

        for owner, field, folder, kind, asset in required_assets:
            setattr(owner, field, copy_asset(asset, folder, kind))

        for shot in project.shots:
            for kind, folder in (("image", "images"), ("audio", "audio")):
                history = []
                for item in getattr(shot, f"{kind}_history"):
                    try:
                        asset = resolve_asset(item["path"])
                        entry = {**item, "path": copy_asset(asset, folder, kind)}
                    except ValueError:
                        continue
                    history.append(entry)
                setattr(shot, f"{kind}_history", history)
        cover = source / "cover" / "cover.png"
        if cover.is_file() and cover.resolve().is_relative_to(source):
            target = staged / "cover" / "cover.png"
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cover, target)

        try:
            store.save(project, staged_copy=staged)
        except Exception:
            if not staged.exists():
                store.recover_project_import(project.id)
            raise
        store.recover_project_import(project.id)
    return project
