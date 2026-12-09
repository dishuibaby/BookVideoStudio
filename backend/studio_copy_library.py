"""Independent manuscript identities and project version references."""

import re


DOCUMENT_PREFIX = "studio_copy_document:"
VERSIONS = "studio_copy_versions"
LINKS = "studio_copy_links"


def is_copy_document(value):
    return isinstance(value, str) and re.fullmatch(r"copy-[a-f0-9]{32}", value) is not None


def linked_state(value):
    if not isinstance(value, dict):
        return {"documents": [], "active": None}
    documents = value.get("documents", [])
    active = value.get("active")
    return {
        "documents": [item for item in documents if is_copy_document(item)] if isinstance(documents, list) else [],
        "active": active if isinstance(active, dict) else None,
    }


def revision_summary(entry):
    return {key: entry[key] for key in ("id", "number", "name", "created")}
