"""Local, lossless picture budgeting for the explicitly chosen economy mode."""
from __future__ import annotations

import math
import re

from .core import Shot, digest
from .storyboard_policy import content_char_count, estimate_duration_seconds

ECONOMY_MODE = "paragraph_economy_v1"
NATURAL_PARAGRAPH_MODE = "paragraph_natural_v1"
SECONDS_PER_PICTURE = 40.0


def paragraph_budget(project):
    """Preview without mutation; a saved budget survives automatic rewrites."""
    saved = project.paragraph_budget
    text_hash = digest(project.working_text)
    if (saved.get("policy") == ECONOMY_MODE and saved.get("text_hash") == text_hash
            and (project.shots or saved.get("speed") == project.speed)):
        return dict(saved)
    seconds = estimate_duration_seconds(project.working_text, project.speed)
    maximum = max(1, math.ceil(seconds / SECONDS_PER_PICTURE)) if seconds else 0
    minimum = max(1, maximum - 1) if maximum else 0
    return {"policy": ECONOMY_MODE, "text_hash": text_hash, "speed": project.speed,
            "estimated_seconds": seconds, "minimum": minimum, "maximum": maximum}


def lock_paragraph_budget(project):
    if project.split_mode == "paragraph":
        project.paragraph_budget = paragraph_budget(project)


def preserve_paragraph_budget(project, source, revised):
    """Advance only a budget bound to this exact pre-rewrite source."""
    if (project.split_mode == "paragraph" and project.paragraph_budget
            and (project.paragraph_budget.get("text_hash") == digest(source)
                 or (source.strip() == project.working_text.strip()
                     and project.paragraph_budget.get("text_hash") == digest(project.working_text)))):
        project.paragraph_budget = {**project.paragraph_budget, "text_hash": digest(revised)}


def split_economy_paragraphs(project):
    """Merge short lines and split long paragraphs within a fixed image cap.

    No model is called. Every original character, including whitespace, belongs
    to one contiguous source range. Sentence/paragraph ends are preferred;
    clauses and exact text boundaries handle exceptionally long sentences.
    """
    text = project.working_text
    budget = paragraph_budget(project)
    total = content_char_count(text)
    if not total:
        return []
    groups = min(total, budget["maximum"])
    prefix = [0]
    for char in text:
        prefix.append(prefix[-1] + int(not char.isspace()))
    boundaries = []
    for match in re.finditer(r'[。！？；!?;]+[”’"\'）】》」』]*\s*|(?<!\d)\.(?!\d)\s*|\n+', text):
        boundaries.append((match.end(), 0))
    for match in re.finditer(r'[，,、：:]\s*', text):
        boundaries.append((match.end(), 1))
    result = []
    start = 0
    for remaining_groups in range(groups, 1, -1):
        remaining = total - prefix[start]
        target = remaining / remaining_groups
        candidates = [(abs(prefix[end] - prefix[start] - target), strength, end)
                      for end, strength in boundaries
                      if end > start and target * .65 <= prefix[end] - prefix[start] <= target * 1.35
                      and total - prefix[end] >= remaining_groups - 1]
        strong = [item for item in candidates if item[1] == 0]
        if strong or candidates:
            end = min(strong or candidates)[2]
        else:
            wanted = prefix[start] + max(1, round(target))
            end = start + 1
            while end < len(text) and prefix[end] < wanted:
                end += 1
            while end < len(text) and text[end].isspace():
                end += 1
        result.append(Shot(text=text[start:end], source_range=[start, end]))
        start = end
    result.append(Shot(text=text[start:], source_range=[start, len(text)]))
    # A short closing fragment can share the previous picture, but never drop
    # below the displayed budget range (five minutes: seven to eight pictures).
    if (len(result) > max(1, budget["minimum"])
            and content_char_count(result[-1].text) < total / groups / 2):
        last = result.pop()
        result[-1].text += last.text
        result[-1].source_range[1] = last.source_range[1]
    return result
