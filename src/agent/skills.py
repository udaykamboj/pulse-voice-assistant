"""Modular skills manager integrating LightAgent SkillManager with SKILL.md resources."""

from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional
from loguru import logger

from LightAgent.skills import Skill, SkillManager


def ensure_default_skills(skills_dir: str = "skills") -> None:
    """Ensure baseline skills exist in the skills directory."""
    base_path = Path(skills_dir)
    base_path.mkdir(parents=True, exist_ok=True)

    # 1. Voice & System Diagnostics Skill
    diag_dir = base_path / "voice_diagnostics"
    diag_dir.mkdir(exist_ok=True)
    diag_skill_md = diag_dir / "SKILL.md"
    if not diag_skill_md.exists():
        diag_skill_md.write_text(
            """---
name: voice_diagnostics
description: Procedures for inspecting real-time audio pipeline health, latency, active TTS voice, and microphone settings.
---

# Voice Diagnostics Skill

## Purpose
Guide the assistant in inspecting, diagnosing, and reporting real-time voice assistant telemetry.

## Instructions
1. When asked about system health, pipeline status, or active audio settings, invoke `get_application_state`.
2. Summarize key telemetry concisely for speech:
   - Pipeline status
   - Active TTS voice (e.g., Parker, Katie, etc.)
   - Session identifier
3. Keep the spoken summary conversational and direct.
""",
            encoding="utf-8",
        )

    # 2. Knowledge Research & Documentation Skill
    kb_dir = base_path / "knowledge_assistant"
    kb_dir.mkdir(exist_ok=True)
    kb_skill_md = kb_dir / "SKILL.md"
    if not kb_skill_md.exists():
        kb_skill_md.write_text(
            """---
name: knowledge_assistant
description: Instructions for retrieving and citing internal reference documentation with factual accuracy.
---

# Knowledge Assistant Skill

## Purpose
Provide authoritative, citation-aware answers using indexed reference documentation.

## Instructions
1. When answering factual questions regarding system architecture, audio constraints, or interruptions, invoke `search_knowledge_base`.
2. Base your response strictly on the retrieved facts.
3. If no matching documentation is found, state what is known honestly without hallucinating technical specifications.
""",
            encoding="utf-8",
        )


def init_skills(skills_dir: str = "skills") -> SkillManager:
    """Initialize LightAgent SkillManager and discover all available skills."""
    ensure_default_skills(skills_dir)
    manager = SkillManager(skills_directories=[skills_dir])
    discovered = manager.discover_skills()
    logger.info(f"SkillManager initialized: discovered {len(discovered)} skills ({[s.name for s in discovered]})")
    return manager
