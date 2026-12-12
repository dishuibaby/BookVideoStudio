from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import tempfile
from datetime import datetime
from pathlib import Path
from studio_cover import crop_cover_to_3x4


AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".mp4", ".wma", ".aiff"}


def _key(items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _file_signature(path, info):
    return [path.suffix.lower(), info.st_size, info.st_mtime_ns]


def _has_archived_size(path, expected_size):
    try:
        info = path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    return stat.S_ISREG(info.st_mode) and info.st_size == expected_size


def _publish_files(folder, sources, check):
    if folder.is_dir():
        if not all(_has_archived_size(folder / name, size) for name, _, size in sources):
            raise ValueError(f"归档目录中的文件不完整：{folder}")
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".studio-archive-", dir=folder.parent) as temporary:
        staging = Path(temporary) / "files"
        staging.mkdir()
        for name, source, _ in sources:
            check()
            shutil.copy2(source, staging / name)
        check()
        staging.rename(folder)


def project_archive_directory(root, title, project_id):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:48] or "project"
    return root / f"{name}-{project_id[:8]}"


def project_dated_archive_directory(root: Path, title: str, created_at: str = "", project_id: str = "") -> Path:
    date_match = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(created_at or "").strip())
    date_part = "".join(date_match.groups()) if date_match else datetime.now().strftime("%Y%m%d")
    clean_name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(title or "")).strip(" .")[:48]
    if not clean_name:
        clean_name = f"project-{str(project_id or '')[:8]}"
    return Path(root) / f"{date_part} {clean_name}"


def _is_same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def _unique_archive_target(target: Path, project_id: str, old_path: Path | None = None) -> Path:
    if not target.exists() or (old_path is not None and _is_same_path(old_path, target)):
        return target
    suffix = str(project_id or "")[:8] or "dup"
    candidate = target.parent / f"{target.name}-{suffix}"
    idx = 2
    while candidate.exists() and (old_path is None or not _is_same_path(old_path, candidate)):
        candidate = target.parent / f"{target.name}-{suffix}-{idx}"
        idx += 1
    return candidate


def _safe_rename_dir(old_path: Path, target: Path) -> Path:
    if str(old_path) == str(target):
        return old_path
    try:
        # Windows NTFS case-only rename requires an intermediate temporary directory name.
        if (
            old_path.parent == target.parent
            and old_path.name.lower() == target.name.lower()
            and old_path.name != target.name
        ):
            tmp_path = old_path.parent / f".rename-{old_path.name}-{id(old_path)}"
            while tmp_path.exists():
                tmp_path = old_path.parent / f"{tmp_path.name}_"
            old_path.rename(tmp_path)
            tmp_path.rename(target)
            return target
        target.parent.mkdir(parents=True, exist_ok=True)
        old_path.rename(target)
        return target
    except OSError:
        return old_path


def sync_project_archive_directory(
    root: Path,
    title: str,
    created_at: str = "",
    project_id: str = "",
    existing_dir: str = "",
) -> Path:
    if existing_dir:
        old_path = Path(existing_dir)
        date_prefix = re.match(r"^(\d{4})(\d{2})(\d{2})\s+", old_path.name)
        effective_created = f"{date_prefix.group(1)}-{date_prefix.group(2)}-{date_prefix.group(3)}" if date_prefix else created_at
        if old_path.is_dir():
            desired = project_dated_archive_directory(
                old_path.parent, title, created_at=effective_created, project_id=project_id,
            )
            if str(old_path) == str(desired):
                return old_path
            target = _unique_archive_target(desired, project_id, old_path=old_path)
            if str(old_path) == str(target):
                return old_path
            return _safe_rename_dir(old_path, target)
        desired = project_dated_archive_directory(
            Path(root), title, created_at=effective_created, project_id=project_id,
        )
        target = _unique_archive_target(desired, project_id)
        target.mkdir(parents=True, exist_ok=True)
        return target

    desired = project_dated_archive_directory(Path(root), title, created_at=created_at, project_id=project_id)
    target = _unique_archive_target(desired, project_id)
    target.mkdir(parents=True, exist_ok=True)
    return target


def sync_materials_archive_directory(title: str, project_id: str, archive_path: str) -> str:
    raw = str(archive_path or "").strip()
    pid_prefix = str(project_id or "")[:8]
    if not raw or not pid_prefix:
        return raw
    pkg_path = Path(raw)
    proj_folder = pkg_path.parent
    if not proj_folder.name.endswith(f"-{pid_prefix}"):
        return raw
    new_folder = project_archive_directory(proj_folder.parent, title, project_id)
    if str(new_folder) == str(proj_folder) or not proj_folder.is_dir():
        return raw
    case_only = (
        proj_folder.parent == new_folder.parent
        and proj_folder.name.lower() == new_folder.name.lower()
        and proj_folder.name != new_folder.name
    )
    if new_folder.exists() and not case_only:
        return raw
    renamed = _safe_rename_dir(proj_folder, new_folder)
    return str(renamed / pkg_path.name)


def ensure_project_archive_directory(
    root: Path,
    title: str,
    created_at: str = "",
    project_id: str = "",
    existing_dir: str = "",
) -> Path:
    return sync_project_archive_directory(
        root, title, created_at=created_at, project_id=project_id, existing_dir=existing_dir,
    )


def archive_project_assets(
    dest_dir: Path,
    project: Any,
    project_dir: Path,
    *,
    cover_9x16: Path | None = None,
    cover_3x4: Path | None = None,
    cover_draft: dict[str, Any] | None = None,
    concat_audio_fn: Any = None,
) -> list[str]:
    """Save compact categorized project assets (cover, voiceover, original/recreated copy, basic info)."""
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved_files: list[str] = []

    # 1. 封面图片（9:16 与 3:4，直接放在归档根目录）
    if cover_9x16 and cover_9x16.is_file():
        out_9x16 = dest_dir / f"封面-9x16{cover_9x16.suffix.lower() or '.png'}"
        shutil.copy2(cover_9x16, out_9x16)
        saved_files.append(str(out_9x16))
        if not (cover_3x4 and cover_3x4.is_file()):
            out_3x4 = dest_dir / "封面-3x4.png"
            crop_cover_to_3x4(cover_9x16, out_3x4)
            saved_files.append(str(out_3x4))
    if cover_3x4 and cover_3x4.is_file():
        out_3x4 = dest_dir / f"封面-3x4{cover_3x4.suffix.lower() or '.png'}"
        shutil.copy2(cover_3x4, out_3x4)
        saved_files.append(str(out_3x4))

    # 2. 分镜图片（仅保存当前启用镜头，按镜号命名）
    shots = getattr(project, "shots", []) or []
    shot_img_dir = dest_dir / "分镜图片"
    for index, shot in enumerate(shots, 1):
        img_raw = str(getattr(shot, "image", "") or "").strip()
        if not img_raw:
            continue
        img_path = Path(img_raw)
        if img_path.is_file():
            shot_img_dir.mkdir(parents=True, exist_ok=True)
            dst_img = shot_img_dir / f"{index:03d}{img_path.suffix.lower() or '.png'}"
            shutil.copy2(img_path, dst_img)
            saved_files.append(str(dst_img))

    # 3. 配音（整段配音直接放在归档根目录并命名为「配音」，各镜配音片段保留在「分镜配音/」）
    imported_full_dir = Path(project_dir) / "audio" / "imported" / "full"
    imported_files = (
        sorted(
            (p for p in imported_full_dir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_SUFFIXES),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if imported_full_dir.is_dir()
        else []
    )
    if imported_files:
        src_audio = imported_files[0]
        dst_audio = dest_dir / f"配音{src_audio.suffix.lower()}"
        shutil.copy2(src_audio, dst_audio)
        saved_files.append(str(dst_audio))

    shot_audios: list[tuple[int, Path]] = []
    for index, shot in enumerate(shots, 1):
        aud_raw = str(getattr(shot, "audio", "") or "").strip()
        if not aud_raw:
            continue
        aud_path = Path(aud_raw)
        if aud_path.is_file():
            shot_audios.append((index, aud_path))

    if shot_audios:
        shot_aud_dir = dest_dir / "分镜配音"
        shot_aud_dir.mkdir(parents=True, exist_ok=True)
        for index, aud_path in shot_audios:
            dst_shot_aud = shot_aud_dir / f"{index:03d}{aud_path.suffix.lower() or '.mp3'}"
            shutil.copy2(aud_path, dst_shot_aud)
            saved_files.append(str(dst_shot_aud))
        if not imported_files:
            if len(shot_audios) == 1 or concat_audio_fn is None:
                src_audio = shot_audios[0][1]
                dst_audio = dest_dir / f"配音{src_audio.suffix.lower() or '.mp3'}"
                shutil.copy2(src_audio, dst_audio)
                saved_files.append(str(dst_audio))
            else:
                dst_audio = dest_dir / "配音.mp3"
                concat_audio_fn([str(p) for _, p in shot_audios], dst_audio)
                saved_files.append(str(dst_audio))

    # 4. 文案（对标文案、二创文案、配音文案、分镜脚本直接放在归档根目录）
    orig = str(getattr(project, "original_text", "") or "").strip()
    if orig:
        orig_file = dest_dir / "对标文案.txt"
        orig_file.write_text(orig, encoding="utf-8")
        saved_files.append(str(orig_file))
    working = str(getattr(project, "working_text", "") or "").strip()
    if working:
        work_file = dest_dir / "二创文案.txt"
        work_file.write_text(working, encoding="utf-8")
        saved_files.append(str(work_file))
        pmap = getattr(project, "pronunciation_map", None)
        if isinstance(pmap, dict) and pmap:
            voice_txt = working
            for k in sorted(pmap.keys(), key=len, reverse=True):
                if k and pmap[k]:
                    voice_txt = voice_txt.replace(k, str(pmap[k]))
            if voice_txt != working:
                voice_file = dest_dir / "配音文案.txt"
                voice_file.write_text(voice_txt, encoding="utf-8")
                saved_files.append(str(voice_file))
    if shots:
        script_lines = [f"# {getattr(project, 'title', '') or '分镜脚本'}（共 {len(shots)} 镜）", ""]
        for index, shot in enumerate(shots, 1):
            narration = str(getattr(shot, "narration", "") or getattr(shot, "text", "") or "").strip()
            prompt_txt = str(getattr(shot, "prompt", "") or "").strip()
            script_lines.append(f"## 镜 {index:03d}")
            if narration:
                script_lines.append(f"- 旁白：{narration}")
            if prompt_txt:
                script_lines.append(f"- 画面：{prompt_txt}")
            script_lines.append("")
        script_file = dest_dir / "分镜脚本.md"
        script_file.write_text("\n".join(script_lines), encoding="utf-8")
        saved_files.append(str(script_file))

    # 5. 标题、副标题、对标链接、评论区引导等基本信息（精简纯文本，不存冗余大体积缓存）
    intake = project.intake_info if isinstance(getattr(project, "intake_info", None), dict) else {}
    draft_cfg = cover_draft if isinstance(cover_draft, dict) else {}
    main_title = str(draft_cfg.get("main_title") or intake.get("cover_main_title") or getattr(project, "cover_title", "") or "").strip()
    sub_title = str(draft_cfg.get("subtitle") or intake.get("cover_sub_title") or "").strip()
    episode_tag = str(draft_cfg.get("episode_tag") or "").strip()
    visual_prompt = str(draft_cfg.get("visual_prompt") or intake.get("cover_visual_prompt") or "").strip()
    tags = [str(t).strip() for t in (getattr(project, "video_tags", None) or []) if str(t).strip()]
    comment_guide = str(getattr(project, "comment_guide", "") or "").strip()
    video_url = str(getattr(project, "video_url", "") or "").strip()
    latest_export = ""
    for item in reversed(getattr(project, "exports", None) or []):
        if isinstance(item, dict) and item.get("path"):
            latest_export = str(item["path"])
            break
    info_lines = [
        f"# {getattr(project, 'title', '') or '未命名项目'}",
        "",
        f"- 项目 ID：`{getattr(project, 'id', '')}`",
        f"- 创建时间：{getattr(project, 'created', '')}",
        f"- 赛道分类：{getattr(project, 'category', '')}",
        f"- 书名：{getattr(project, 'book_name', '') or '未填写'}",
        f"- 作者：{getattr(project, 'book_author', '') or '未填写'}",
        f"- 对标链接：{video_url or '无'}",
        f"- 分镜数量：{len(shots)} 镜",
        f"- 封面主标题：{main_title or '未填写'}",
        f"- 封面副标题：{sub_title or '未填写'}",
        f"- 分集标签：{episode_tag or '无'}",
        f"- 封面画面内容：{visual_prompt or '未填写'}",
        f"- 视频发布简介：{str(getattr(project, 'video_description', '') or '').strip() or '无'}",
        f"- 话题标签：{' '.join(tags) if tags else '无'}",
        f"- 评论区引导：{comment_guide or '无'}",
        f"- 最近剪映草稿：{latest_export or '尚未导出'}",
    ]
    info_file = dest_dir / "基本信息.md"
    info_file.write_text("\n".join(info_lines) + "\n", encoding="utf-8")
    saved_files.append(str(info_file))
    return saved_files


def archive_shots(folder, project, check):
    files = []
    signature = [project.id]
    for index, shot in enumerate(project.shots, 1):
        for kind, value in (("image", shot.image), ("audio", shot.audio)):
            path = Path(value)
            facts = _file_signature(path, path.stat())
            files.append((f"{index:03d}-{kind}{facts[0]}", path, facts[1]))
            signature.append([shot.id, kind, facts])
    package = folder / f"materials-{_key(signature)}"
    _publish_files(package, files, check)
    return package


def _audio_in_draft(draft):
    manifest = json.loads((draft / "hu-buddy-manifest.json").read_text(encoding="utf-8"))
    materials = (draft / "materials").resolve()
    for item in manifest["materials"]:
        path = (draft / item["path"]).resolve()
        if path.parent == materials and path.suffix.lower() in AUDIO_SUFFIXES:
            try:
                info = path.stat()
            except FileNotFoundError as exc:
                raise ValueError(f"剪映草稿音频缺失：{path.name}") from exc
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"剪映草稿音频缺失：{path.name}")
            yield path, item.get("sha256") or _file_signature(path, info), info.st_size


def archive_draft_audio(package, draft, check):
    audio = list(_audio_in_draft(Path(draft)))
    if not audio:
        return None
    backup = package / "draft-audio" / f"export-{_key(sorted((path.name, digest) for path, digest, _ in audio))}"
    _publish_files(backup, [(path.name, path, size) for path, _, size in audio], check)
    return backup
