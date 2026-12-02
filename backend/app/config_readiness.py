"""First-run provider readiness without exposing locally stored secrets."""
from __future__ import annotations

import os
from pathlib import Path

from .core import Secrets, digest
from .stepfun_compat import STEPFUN_DEFAULT_VOICE

REQUIRED_KINDS = ("llm", "image", "tts")
KIND_NAMES = {"llm": "LLM 文案", "image": "AI 生图", "tts": "TTS 配音"}
STATE_ORDER = ("missing", "pending_test", "failed", "done")


def profile_fingerprint(profile: dict) -> str:
    return digest({key: profile.get(key, "") for key in (
        "id", "kind", "provider", "base_url", "model", "account"
    )})


def mark_profile_tested(store, profile: dict) -> None:
    tested = dict(store.setting("configuration_tests", {}))
    tested[profile["kind"]] = profile_fingerprint(profile)
    failures = dict(store.setting("configuration_failures", {}))
    failures.pop(profile["kind"], None)
    store.set_setting("configuration_tests", tested)
    store.set_setting("configuration_failures", failures)


def mark_profile_failed(store, profile: dict) -> None:
    failures = dict(store.setting("configuration_failures", {}))
    failures[profile["kind"]] = profile_fingerprint(profile)
    store.set_setting("configuration_failures", failures)


def invalidate_profile_test(store, kind: str) -> None:
    tested = dict(store.setting("configuration_tests", {}))
    tested.pop(kind, None)
    store.set_setting("configuration_tests", tested)
    failures = dict(store.setting("configuration_failures", {}))
    failures.pop(kind, None)
    store.set_setting("configuration_failures", failures)


def _secret_saved(profile: dict) -> bool:
    try:
        return bool(Secrets.get(profile.get("secret_ref", "")))
    except Exception:
        return False


def default_draft_root() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    candidate = Path(local) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"
    return candidate if candidate.is_dir() else None


def ensure_draft_root(store) -> str:
    """Adopt the standard JianyingPro draft folder the first time it is found."""
    current = str(store.setting("draft_root", "") or "").strip()
    if current:
        return current
    found = default_draft_root()
    if found:
        store.set_setting("draft_root", str(found))
        return str(found)
    return ""


def configuration_status(store, profiles: list[dict]) -> dict:
    by_id = {profile.get("id"): profile for profile in profiles if isinstance(profile, dict)}
    tested = store.setting("configuration_tests", {})
    failures = store.setting("configuration_failures", {})
    items = []
    for kind in REQUIRED_KINDS:
        profile = by_id.get(store.setting("active_" + kind, ""), {})
        saved = bool(profile) and _secret_saved(profile)
        fingerprint = profile_fingerprint(profile) if profile else ""
        verified = saved and tested.get(kind) == fingerprint
        failed = saved and not verified and failures.get(kind) == fingerprint
        state = "done" if verified else "failed" if failed else "pending_test" if saved else "missing"
        items.append({"id": kind, "name": KIND_NAMES[kind], "state": state,
                      "profile": profile.get("name", "尚未选择")})

    voice = str(store.setting("default_voice", STEPFUN_DEFAULT_VOICE) or "").strip()
    items.append({"id": "voice", "name": "默认音色", "state": "done" if voice else "missing",
                  "profile": voice or "尚未选择"})

    output = Path(store.setting("output_dir", str(store.root / "exports")))
    writable = False
    try:
        output.mkdir(parents=True, exist_ok=True)
        probe = output / ".hu-buddy-write-test"
        probe.write_bytes(b"ok")
        probe.unlink()
        writable = True
    except OSError:
        pass
    items.append({"id": "output", "name": "输出目录", "state": "done" if writable else "missing",
                  "profile": str(output)})

    draft_text = str(store.setting("draft_root", "") or "").strip()
    draft_ready = bool(draft_text) and Path(draft_text).is_dir()
    items.append({"id": "draft", "name": "剪映草稿目录", "state": "done" if draft_ready else "missing",
                  "profile": draft_text or "尚未设置（导出前会自动提示）"})

    clone_ready = any(
        voice.get("kind") == "克隆"
        for profile in profiles if profile.get("kind") == "tts"
        for voice in store.voices(profile.get("account", profile.get("id", "")))
    )
    return {
        "items": items,
        "complete": all(item["state"] == "done" for item in items),
        "completed": sum(item["state"] == "done" for item in items),
        "total": len(items),
        "clone_ready": clone_ready,
    }
