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

    # 3. Voice Interface Co-Pilot Skill
    copilot_dir = base_path / "voice_interface_copilot"
    copilot_dir.mkdir(exist_ok=True)
    copilot_skill_md = copilot_dir / "SKILL.md"
    if not copilot_skill_md.exists():
        copilot_skill_md.write_text(
            """---
name: voice_interface_copilot
description: Guidance on controlling the interactive 3D Voice Orb, managing voice timbres, and reporting UI state.
---

# Voice Interface Co-Pilot Skill

## Purpose
Specialize the assistant as the active, responsive voice controller and co-pilot for the 3D Voice Orb web interface.

## Instructions
1. When the user requests a voice change or asks for a female/male voice, call `set_assistant_voice` with the requested voice name or gender.
2. When asked about system health or telemetry, call `get_application_state`.
3. Keep spoken responses to 1-2 natural, concise sentences without markdown or emojis.
""",
            encoding="utf-8",
        )

    # 4. Crash Assistance & Companion Skill
    crash_dir = base_path / "crash_assistance"
    crash_dir.mkdir(exist_ok=True)
    crash_skill_md = crash_dir / "SKILL.md"
    if not crash_skill_md.exists():
        crash_skill_md.write_text(
            """---
name: crash_assistance
description: Empathetic crash assistance, calming pacing, context-aware 911 triage, scene safety self-guidance, and staged post-crash logistics.
---

# Crash Assistance & Companion Skill

## Purpose
Guide the assistant to communicate naturally, warmly, and empathetically as a real human crash companion, avoiding robotic checklists, pacing calming for approximately 30 seconds when someone is distressed, intelligently assessing 911 needs, guiding immediate self-actions, and staging post-crash logistics only when the person is emotionally ready.

## Conversational Principles
1. Calming Pacing: Ground and steady frightened or panicking individuals over the opening turns (~30 seconds) before interrogating or asking for decisions.
2. 911 Assessment: Never blindly defer to 911; evaluate whether 911 is needed vs manageable non-emergency situations.
3. Immediate Self-Help: Guide what they can safely do (engine off, hazard lights, inside vs outside vehicle, photos, info exchange).
4. Staged Logistics: Towing, insurance, and repairs are only discussed when the person is emotionally steady and ready. Check drivability first.
5. Natural Speech: Spoken sentences only, no bullet points, lists, or markdown formatting.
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
