from __future__ import annotations

import hashlib
import json
import re
import shutil
import stat
import tempfile
from pathlib import Path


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
