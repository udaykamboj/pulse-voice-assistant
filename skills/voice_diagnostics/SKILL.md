---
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
