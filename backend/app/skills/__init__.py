"""Skills: folders of instructions the user installed (Flow 3.0, Work mode).

``SkillLibrary.load`` reads them once per conversation, ``skills_prompt`` lists
them for the system prompt, and the tools in ``tools/skills.py`` hand a skill's
instructions and files to the model when it asks.
"""

from __future__ import annotations

from .library import Skill, SkillLibrary, SkillProblem, SkillSource
from .prompt import MAX_PROMPT_CHARS, skills_prompt

__all__ = [
    "MAX_PROMPT_CHARS",
    "Skill",
    "SkillLibrary",
    "SkillProblem",
    "SkillSource",
    "skills_prompt",
]
