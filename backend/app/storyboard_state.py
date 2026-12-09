"""Storyboard provenance shared by UI, queue, paid actions and export."""
from .core import digest
from .paragraph_storyboard import ECONOMY_MODE, NATURAL_PARAGRAPH_MODE


def storyboard_mode_current(project):
    if not project.shots:
        return True
    if project.split_mode == "paragraph":
        if project.storyboard_mode == NATURAL_PARAGRAPH_MODE:
            return project.storyboard_text_hash == digest(project.working_text)
        budget = project.paragraph_budget
        return bool(project.storyboard_mode == ECONOMY_MODE
                    and budget.get("policy") == ECONOMY_MODE
                    and budget.get("text_hash") == digest(project.working_text)
                    and budget.get("minimum", 1) <= len(project.shots) <= budget.get("maximum", 0))
    return project.storyboard_mode in ("", "ai")


def require_current_storyboard(project):
    if not storyboard_mode_current(project):
        raise ValueError("分镜方式或省图预算已变更，请返回文案页重新生成分镜；旧素材文件保留")
