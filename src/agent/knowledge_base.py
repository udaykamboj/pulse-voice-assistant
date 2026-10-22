"""Reference knowledge base for the Pipecat + LightAgent hybrid assistant.

Provides fast lexical FTS5 retrieval over documentation, operational procedures,
and domain reference material with source-aware chunk provenance.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from loguru import logger

from LightAgent.knowledge import (
    RetrievalDocument,
    RetrievalResult,
    SqliteFTSRetrievalProvider,
)


# Default seeded knowledge documents about the voice assistant's features & operational procedures
DEFAULT_SYSTEM_DOCS = [
    {
        "title": "Voice Assistant System Architecture",
        "source": "docs/architecture.md",
        "content": (
            "The assistant runs as a Pipecat + LightAgent hybrid architecture. "
            "Pipecat manages real-time 16kHz audio input, Silero voice activity detection (VAD), "
            "WhisperKit large-v3 on-device live speech-to-text (STT), Cartesia Sonic 24kHz neural text-to-speech (TTS), "
            "and barge-in interruption handling. LightAgent serves as the core reasoning and agent brain, "
            "handling dynamic context compaction, tool dispatching, session persistence, skills, and memory."
        ),
    },
    {
        "title": "Audio Input & Microphone Configuration",
        "source": "docs/audio_controls.md",
        "content": (
            "The assistant operates with 16kHz mono audio input. Silero VAD operates with 0.7 confidence "
            "threshold and 120ms voice start detection to prevent room clicks and background noise from interrupting. "
            "The microphone defaults to muted upon page load for privacy. Users can toggle mute via the microphone button "
            "or keyboard shortcuts. When muted, no audio samples are transmitted to the STT model."
        ),
    },
    {
        "title": "Text-to-Speech Engine & Voices",
        "source": "docs/tts_voices.md",
        "content": (
            "The primary speech engine is Cartesia Sonic (sonic-3.6) with sub-40ms latency and 24kHz sample rate. "
            "Available voices include Parker (Supportive Pal), Katie (Friendly Fixer), Max (Conversational Support), "
            "Brooke (Confident & Warm), Gareth (Conversational Specialist), Harlow (Warm Professional), "
            "Sarah (Calm & Mindful), and Alaric (Wise & Expressive). Fallback engine is local on-device Qwen3-TTS."
        ),
    },
    {
        "title": "Barge-in and Interruption Protocol",
        "source": "docs/interruptions.md",
        "content": (
            "When the assistant is speaking and the user begins talking, genuine transcribed human speech triggers "
            "an InterruptionFrame in Pipecat. This immediately cancels active Web Audio playback on the browser client, "
            "notifies Cartesia TTS to halt synthesis, and signals LightAgent via CancellationToken to abort the active turn."
        ),
    },
]

# Common conversational words that do not trigger domain knowledge retrieval
COMMON_CONVERSATIONAL_STOPWORDS = {
    "hello", "hi", "hey", "how", "are", "you", "doing", "today", "there", "what",
    "is", "the", "a", "an", "and", "or", "to", "for", "in", "on", "at", "by", "of",
    "with", "tell", "me", "can", "could", "would", "please", "thanks", "thank",
    "good", "morning", "afternoon", "evening", "night", "talk", "chat", "speak",
    "who", "which", "when", "where", "why", "be", "been", "being", "have", "has",
    "had", "do", "does", "did", "will", "shall", "may", "might", "must", "my",
    "your", "his", "her", "its", "our", "their", "this", "that", "these", "those",
    "just", "about", "like", "know", "think", "see", "look", "want", "need", "so",
}


class KnowledgeBase:
    """Fast, deterministic SQLite FTS5 lexical retrieval provider with source-aware provenance."""

    def __init__(self, db_path: str = "data/knowledge.db"):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.provider = SqliteFTSRetrievalProvider(str(self.db_path), chunk_size=800, chunk_overlap=80)
        self._ensure_seed_docs()

    def _ensure_seed_docs(self) -> None:
        """Seed default operational documents if knowledge base is empty."""
        try:
            existing = self.provider.list_documents()
            if not existing:
                logger.info("KnowledgeBase: Seeding initial reference documentation...")
                for doc in DEFAULT_SYSTEM_DOCS:
                    self.add_document(
                        title=doc["title"],
                        content=doc["content"],
                        source=doc["source"],
                    )
        except Exception as e:
            logger.warning(f"KnowledgeBase seed error: {e}")

    def add_document(self, title: str, content: str, source: str = "custom") -> str:
        """Ingest a reference document into the FTS5 indexed knowledge store."""
        doc = RetrievalDocument(
            title=title,
            content=content,
            source=source,
        )
        return self.provider.ingest(doc)

    def search(self, query: str, limit: int = 3, filter_stopwords: bool = False) -> List[RetrievalResult]:
        """Search indexed reference knowledge using fast lexical SQLite FTS5 matching."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return []

        # Remove common punctuation for clean FTS query terms
        clean_terms = re.findall(r"\b[a-zA-Z0-9_-]{3,}\b", cleaned_query)
        if filter_stopwords:
            clean_terms = [t for t in clean_terms if t.lower() not in COMMON_CONVERSATIONAL_STOPWORDS]

        if not clean_terms:
            return []

        fts_query = " OR ".join(clean_terms[:6])
        try:
            return self.provider.search(fts_query, limit=limit)
        except Exception as e:
            logger.debug(f"FTS search error for '{fts_query}': {e}")
            return []

    def get_relevant_context(self, user_query: str, limit: int = 2) -> str:
        """Deterministic fast-path retrieval: returns formatted passages with citations if relevant terms match.

        Only injects knowledge if the user query contains substantive keywords matching reference docs.
        Avoids redundant LLM planning calls on basic conversational turns.
        """
        # Filter stopwords so everyday chit-chat ("Hello, how are you today?") takes the sub-millisecond fast path
        results = self.search(user_query, limit=limit, filter_stopwords=True)
        if not results:
            return ""

        context_lines = ["Verified Reference Knowledge (use when answering related questions):"]
        for r in results:
            title = r.title or "Documentation"
            source = r.source or "knowledge"
            snippet = r.content.strip().replace("\n", " ")
            context_lines.append(f"- [{source} | {title}]: {snippet}")

        return "\n".join(context_lines)
