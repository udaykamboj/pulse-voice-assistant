"""Unified context and memory manager for the Pipecat + LightAgent hybrid assistant.

Provides:
- UserProfileManager: Persistent authorized user facts and preferences.
- SessionContextManager: Event-sourced session persistence using LightAgent SessionStore,
  ContextCompactor, and token budgeting.
"""

from __future__ import annotations

import json
import os
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from loguru import logger

from LightAgent.session import (
    ContextBudget,
    ContextCompactor,
    InMemorySessionStore,
    Session,
    SessionEvent,
    SessionStore,
    SqliteSessionStore,
)


@dataclass
class UserProfile:
    """User profile data containing authorized preferences and established facts."""

    user_id: str = "default_user"
    name: Optional[str] = None
    preferred_tone: str = "concise, warm, conversational"
    facts: Dict[str, Any] = field(default_factory=dict)
    preferences: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UserProfile":
        return cls(
            user_id=data.get("user_id", "default_user"),
            name=data.get("name"),
            preferred_tone=data.get("preferred_tone", "concise, warm, conversational"),
            facts=dict(data.get("facts", {})),
            preferences=dict(data.get("preferences", {})),
        )


class UserProfileManager:
    """Manages persistent user preferences, authorized facts, and profile retrieval."""

    def __init__(self, storage_path: str = "data/user_profile.json"):
        self.storage_path = Path(storage_path)
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        self._profile: UserProfile = self._load()

    def _load(self) -> UserProfile:
        if self.storage_path.exists():
            try:
                with open(self.storage_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return UserProfile.from_dict(data)
            except Exception as e:
                logger.warning(f"Failed to load user profile from {self.storage_path}: {e}")
        return UserProfile()

    def save(self) -> None:
        try:
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(self._profile.to_dict(), f, indent=2, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Failed to save user profile: {e}")

    def get_profile(self) -> UserProfile:
        return self._profile

    def set_name(self, name: str) -> None:
        self._profile.name = name
        self.save()

    def set_fact(self, key: str, value: Any) -> None:
        self._profile.facts[key] = value
        self.save()

    def get_fact(self, key: str, default: Any = None) -> Any:
        return self._profile.facts.get(key, default)

    def set_preference(self, key: str, value: Any) -> None:
        self._profile.preferences[key] = value
        self.save()

    def get_preference(self, key: str, default: Any = None) -> Any:
        return self._profile.preferences.get(key, default)

    def to_context_prompt(self) -> str:
        """Render a concise context string for injection into the assistant's context."""
        parts = []
        if self._profile.name:
            parts.append(f"User Name: {self._profile.name}")
        if self._profile.preferred_tone:
            parts.append(f"Tone Preference: {self._profile.preferred_tone}")
        if self._profile.facts:
            facts_str = "; ".join(f"{k}: {v}" for k, v in self._profile.facts.items())
            parts.append(f"Known User Facts: {facts_str}")
        if self._profile.preferences:
            prefs_str = "; ".join(f"{k}: {v}" for k, v in self._profile.preferences.items())
            parts.append(f"Preferences: {prefs_str}")

        if not parts:
            return ""
        return "User Profile & Preferences:\n" + "\n".join(f"- {p}" for p in parts)

    # --------------------------------------------------------------------------
    # LightAgent MemoryProtocol Implementation
    # --------------------------------------------------------------------------
    def retrieve(self, query: str, user_id: str = "default_user") -> Dict[str, Any]:
        """Retrieve memories conforming to LightAgent MemoryProtocol specifications.
        
        Returns a dictionary with key 'results' containing a list of memory dicts with 'memory'.
        """
        results: List[Dict[str, str]] = []
        if self._profile.name:
            results.append({"memory": f"User's name is {self._profile.name}."})
        if self._profile.preferred_tone:
            results.append({"memory": f"User preferred tone is {self._profile.preferred_tone}."})
        for k, v in self._profile.preferences.items():
            results.append({"memory": f"User preference - {k}: {v}."})
        for k, v in self._profile.facts.items():
            results.append({"memory": f"Known user fact - {k}: {v}."})

        return {"results": results}

    def store(
        self,
        data: str,
        user_id: str = "default_user",
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Store or update user memory conforming to LightAgent MemoryProtocol specifications."""
        cleaned = (data or "").strip()
        if not cleaned:
            return False

        lower = cleaned.lower()
        if "my name is " in lower:
            name_val = cleaned[lower.find("my name is ") + 11:].strip().rstrip(".!?,")
            if name_val:
                self.set_name(name_val)
                return True
        elif "call me " in lower:
            name_val = cleaned[lower.find("call me ") + 8:].strip().rstrip(".!?,")
            if name_val:
                self.set_name(name_val)
                return True

        if metadata and metadata.get("key") and metadata.get("value"):
            self.set_preference(str(metadata["key"]), str(metadata["value"]))
            return True

        return True


class SessionContextManager:
    """Event-sourced session store with compaction, token budgeting, and full transcript preservation."""

    def __init__(
        self,
        db_path: str = "data/sessions.db",
        *,
        max_recent_messages: int = 10,
        max_context_tokens: int = 6000,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            self.session_store: SessionStore = SqliteSessionStore(str(self.db_path))
        except Exception as e:
            logger.warning(f"SqliteSessionStore unavailable ({e}), falling back to InMemorySessionStore.")
            self.session_store = InMemorySessionStore()

        self.max_recent_messages = max_recent_messages
        reserved = min(512, max(64, max_context_tokens // 4))
        self.context_budget = ContextBudget(max_tokens=max_context_tokens, reserved_output_tokens=reserved)
        self.compactor = ContextCompactor()
        self._active_sessions: Dict[str, Session] = {}

    def get_or_create_session(self, session_id: str, user_id: str = "default_user") -> Session:
        """Retrieve existing session from storage or create an initialized session."""
        if session_id in self._active_sessions:
            return self._active_sessions[session_id]

        session = self.session_store.get(session_id)
        if session is None:
            session = Session(session_id=session_id, metadata={"user_id": user_id})
            self.session_store.save(session)

        self._active_sessions[session_id] = session
        return session

    def record_user_turn(self, session_id: str, text: str, user_id: str = "default_user") -> None:
        """Record an immutable user statement event into the session event log."""
        session = self.get_or_create_session(session_id, user_id)
        session.append(
            event_type="user_message",
            data={"role": "user", "content": text, "user_id": user_id},
        )
        self.session_store.save(session)

    def record_assistant_turn(self, session_id: str, text: str, tool_calls: Optional[List[Dict]] = None) -> None:
        """Record an immutable assistant response event into the session event log."""
        session = self.get_or_create_session(session_id)
        session.append(
            event_type="assistant_message",
            data={
                "role": "assistant",
                "content": text,
                "tool_calls": tool_calls or [],
            },
        )
        self.session_store.save(session)

    def record_tool_result(self, session_id: str, tool_name: str, result: Any) -> None:
        """Record an immutable tool execution event into the session event log."""
        session = self.get_or_create_session(session_id)
        session.append(
            event_type="tool_result",
            data={
                "role": "tool",
                "name": tool_name,
                "content": str(result),
            },
        )
        self.session_store.save(session)

    def get_full_history(self, session_id: str) -> List[Dict[str, Any]]:
        """Retrieve the complete, unabridged chronological message history."""
        session = self.get_or_create_session(session_id)
        messages: List[Dict[str, Any]] = []
        for event in session.events:
            if event.type in ("user_message", "assistant_message", "tool_result"):
                role = event.data.get("role")
                content = event.data.get("content", "")
                if role and content is not None:
                    msg = {"role": role, "content": content}
                    if "tool_calls" in event.data and event.data["tool_calls"]:
                        msg["tool_calls"] = event.data["tool_calls"]
                    if "name" in event.data:
                        msg["name"] = event.data["name"]
                    messages.append(msg)
        return messages

    def get_projected_context(
        self,
        session_id: str,
        system_prompt: str,
        user_context: str = "",
        knowledge_context: str = "",
    ) -> List[Dict[str, Any]]:
        """Project an optimized, budget-capped context window for LLM generation.

        Combines:
        1. System prompt + user profile + relevant knowledge.
        2. Compact previous conversation summary if turns exceed budget.
        3. Recent message turns preserved in natural sequence.
        """
        # Assemble comprehensive system instruction
        system_blocks = [system_prompt.strip()]
        if user_context.strip():
            system_blocks.append(user_context.strip())
        if knowledge_context.strip():
            system_blocks.append(knowledge_context.strip())

        full_system_msg = {"role": "system", "content": "\n\n".join(system_blocks)}

        # Fetch conversation turns
        raw_history = self.get_full_history(session_id)

        # Apply LightAgent ContextCompactor with token budget
        all_messages = [full_system_msg] + raw_history
        compaction = self.compactor.compact_to_budget(all_messages, self.context_budget)

        return compaction.messages

    def search_past_turns(self, session_id: str, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Search older conversation turns using case-insensitive keyword matching."""
        history = self.get_full_history(session_id)
        q = query.lower()
        results = []
        for idx, msg in enumerate(history):
            content = str(msg.get("content", ""))
            if q in content.lower():
                results.append({"turn_index": idx, "role": msg.get("role"), "content": content})
                if len(results) >= limit:
                    break
        return results
