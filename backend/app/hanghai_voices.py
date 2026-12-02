"""Shared Aura voices bundled only with HuBuddy4; no credentials or I/O."""
from __future__ import annotations


HANGHAI_VOICES = (
    ('立群', 'moss_audio_6b1797c8-2329-11f1-8c29-36c83b29da67'),
    ('guoli', 'voice_1a8a7fb6-e110-4130-9688-96827a7c13e0'),
)


def voice_options(saved_voices=()):
    """Merge public IDs without overwriting account-owned names or metadata."""
    saved = {item['voice_id']: dict(item) for item in saved_voices}
    rows = []
    for index, (name, voice_id) in enumerate(HANGHAI_VOICES):
        rows.append({'voice_id': voice_id, 'name': name,
                     'kind': '航海默认' if index == 0 else '航海备用',
                     **saved.pop(voice_id, {}), 'default': index == 0})
    rows.extend(saved.values())
    return rows
