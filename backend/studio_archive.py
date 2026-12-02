from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path


AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".mp4", ".wma", ".aiff"}


def _key(items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _file_signature(path):
    info = path.stat()
    return [path.suffix.lower(), info.st_size, info.st_mtime_ns]


def _publish_files(folder, sources, check):
    if folder.is_dir():
        if not all((folder / name).is_file() and (folder / name).stat().st_size == source.stat().st_size
                   for name, source in sources):
            raise ValueError(f"归档目录中的文件不完整：{folder}")
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".studio-archive-", dir=folder.parent) as temporary:
        staging = Path(temporary) / "files"
        staging.mkdir()
        for name, source in sources:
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
            facts = _file_signature(path)
            files.append((f"{index:03d}-{kind}{facts[0]}", path))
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
            if not path.is_file():
                raise ValueError(f"剪映草稿音频缺失：{path.name}")
            yield path, item.get("sha256") or _file_signature(path)


def archive_draft_audio(package, draft, check):
    audio = list(_audio_in_draft(Path(draft)))
    if not audio:
        return None
    backup = package / "draft-audio" / f"export-{_key(sorted((path.name, digest) for path, digest in audio))}"
    _publish_files(backup, [(path.name, path) for path, _ in audio], check)
    return backup
