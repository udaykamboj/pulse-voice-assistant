"""Native LightAgent tool definitions for the hybrid voice assistant.

Provides validated tools with schema info:
- search_knowledge_base: Query local reference documentation.
- get_application_state: Live status and telemetry of pipeline.
- get_current_time_and_date: Precise clock and calendar info.
- calculate_expression: Safe arithmetic and mathematical evaluator.
- save_user_preference: Update user profile and preferences.
- get_user_preferences: Access stored facts and user preferences.
- recall_earlier_conversation: Search earlier conversation turns outside recent context.
"""

from __future__ import annotations

import ast
import math
import operator as op
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional
from loguru import logger

from .context_manager import SessionContextManager, UserProfileManager
from .knowledge_base import KnowledgeBase


# Safe arithmetic operations evaluator using AST
_SAFE_OPERATORS = {
    ast.Add: op.add,
    ast.Sub: op.sub,
    ast.Mult: op.mul,
    ast.Div: op.truediv,
    ast.FloorDiv: op.floordiv,
    ast.Mod: op.mod,
    ast.Pow: op.pow,
    ast.USub: op.neg,
    ast.UAdd: op.pos,
}

_SAFE_FUNCTIONS = {
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "pi": math.pi,
    "e": math.e,
}


def _safe_eval_node(node):
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError(f"Unsupported constant type: {type(node.value)}")
    elif isinstance(node, ast.BinOp):
        left = _safe_eval_node(node.left)
        right = _safe_eval_node(node.right)
        op_func = _SAFE_OPERATORS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported operator: {type(node.op)}")
        return op_func(left, right)
    elif isinstance(node, ast.UnaryOp):
        operand = _safe_eval_node(node.operand)
        op_func = _SAFE_OPERATORS.get(type(node.op))
        if op_func is None:
            raise ValueError(f"Unsupported unary operator: {type(node.op)}")
        return op_func(operand)
    elif isinstance(node, ast.Call):
        func_name = getattr(node.func, "id", None)
        if func_name not in _SAFE_FUNCTIONS:
            raise ValueError(f"Unsupported function call: {func_name}")
        args = [_safe_eval_node(arg) for arg in node.args]
        return _SAFE_FUNCTIONS[func_name](*args)
    elif isinstance(node, ast.Name):
        if node.id in _SAFE_FUNCTIONS:
            return _SAFE_FUNCTIONS[node.id]
        raise ValueError(f"Unsupported identifier: {node.id}")
    else:
        raise ValueError(f"Unsupported expression node: {type(node)}")


SUPPORTED_CARTESIA_VOICES = {
    "parker": {"id": "30894953-bcce-41fe-892c-15ce19c843ff", "gender": "male", "name": "Parker", "desc": "Supportive Pal (Warm & Friendly)"},
    "katie": {"id": "f786b574-daa5-4673-aa0c-cbe3e8534c02", "gender": "female", "name": "Katie", "desc": "Friendly Fixer (Clear & Articulate)"},
    "max": {"id": "3945925b-9143-4b7d-9ab5-cc4878001106", "gender": "male", "name": "Max", "desc": "Conversational Support (Engaging)"},
    "brooke": {"id": "e07c00bc-4134-4eae-9ea4-1a55fb45746b", "gender": "female", "name": "Brooke", "desc": "Confident & Warm"},
    "gareth": {"id": "3a01612e-07da-4a85-bba8-ce10481df477", "gender": "male", "name": "Gareth", "desc": "Conversational Specialist"},
    "harlow": {"id": "6c756032-11c3-4be8-a120-74f9673fb700", "gender": "female", "name": "Harlow", "desc": "Warm Professional"},
    "sarah": {"id": "694f9389-aac1-45b6-b726-9d9369183238", "gender": "female", "name": "Sarah", "desc": "Calm & Mindful"},
    "alaric": {"id": "87748186-23bb-4158-a1eb-332911b0b708", "gender": "male", "name": "Alaric", "desc": "Wise & Expressive"},
}

SUPPORTED_QWEN_VOICES = [
    "serena", "vivian", "aiden", "ryan", "eric", "dylan", "uncle_fu", "ono_anna", "sohee"
]


class ToolFactory:
    """Creates state-bound, validated tools conforming to LightAgent tool_info conventions."""

    def __init__(
        self,
        knowledge_base: KnowledgeBase,
        user_profile_manager: UserProfileManager,
        session_context_manager: SessionContextManager,
        session_id_getter: Callable[[], str],
        app_state_getter: Optional[Callable[[], Dict[str, Any]]] = None,
        voice_updater: Optional[Callable[[str], Any]] = None,
    ):
        self.kb = knowledge_base
        self.user_profile = user_profile_manager
        self.sessions = session_context_manager
        self.get_session_id = session_id_getter
        self.get_app_state = app_state_getter or (lambda: {"status": "active"})
        self.voice_updater = voice_updater

    def create_tools(self) -> List[Callable]:
        """Construct and return all validated tools."""

        # 1. Knowledge Base Search Tool
        def search_knowledge_base(query: str, limit: int = 3) -> str:
            """Search verified internal documentation and operational procedures."""
            results = self.kb.search(query, limit=limit)
            if not results:
                return f"No documentation found matching query: '{query}'."
            entries = []
            for r in results:
                title = r.title or "Doc"
                src = r.source or "internal"
                entries.append(f"[{src} | {title}]:\n{r.content.strip()}")
            return "\n\n".join(entries)

        search_knowledge_base.tool_info = {
            "tool_name": "search_knowledge_base",
            "tool_description": "Search official documentation, system specifications, and operational guidance.",
            "tool_params": [
                {"name": "query", "type": "string", "description": "Search query keywords", "required": True},
                {"name": "limit", "type": "integer", "description": "Maximum passages to return (1-5)", "required": False},
            ],
        }

        # 2. Application State Tool
        def get_application_state() -> str:
            """Inspect real-time voice pipeline state, active voice, audio rates, and telemetry."""
            state = self.get_app_state()
            session_id = self.get_session_id()
            state["session_id"] = session_id
            state["interface"] = "Interactive 3D Voice Orb with real-time frequency reactivity"
            state["pipeline"] = "Pipecat + LightAgent Hybrid Architecture"
            state["vad"] = "Silero VAD (confidence=0.7, speech_threshold=120ms)"
            state.setdefault("stt", "WhisperKit large-v3 (on-device live STT)")
            state["tts"] = f"Cartesia Sonic (active voice: {self.user_profile.get_preference('voice', 'Parker')})"
            return f"Application State & Telemetry: {state}"

        get_application_state.tool_info = {
            "tool_name": "get_application_state",
            "tool_description": "Check current real-time voice assistant telemetry, active voice timbre, and audio status.",
            "tool_params": [],
        }

        # 3. Time and Date Tool
        def get_current_time_and_date(timezone_name: str = "UTC") -> str:
            """Get current exact date, day of week, and time."""
            now_utc = datetime.now(timezone.utc)
            formatted = now_utc.strftime("%A, %B %d, %Y at %I:%M:%S %p UTC")
            return f"Current time ({timezone_name}): {formatted}"

        get_current_time_and_date.tool_info = {
            "tool_name": "get_current_time_and_date",
            "tool_description": "Retrieve the current accurate time, date, and day of the week.",
            "tool_params": [
                {"name": "timezone_name", "type": "string", "description": "Timezone name e.g. UTC, EST", "required": False}
            ],
        }

        # 4. Safe Arithmetic Calculator
        def calculate_expression(expression: str) -> str:
            """Safely evaluate a mathematical expression."""
            cleaned = expression.strip().replace("^", "**")
            try:
                tree = ast.parse(cleaned, mode="eval")
                res = _safe_eval_node(tree.body)
                if isinstance(res, float) and res.is_integer():
                    res = int(res)
                return f"{cleaned} = {res}"
            except Exception as e:
                return f"Calculation error: {e}"

        calculate_expression.tool_info = {
            "tool_name": "calculate_expression",
            "tool_description": "Accurately evaluate mathematical calculations (e.g. '125 * 4.5', 'sqrt(144) + 12').",
            "tool_params": [
                {"name": "expression", "type": "string", "description": "Mathematical formula to compute", "required": True}
            ],
        }

        # 5. User Preferences Setter
        def save_user_preference(key: str, value: str) -> str:
            """Save an established fact or preference about the user to their profile."""
            self.user_profile.set_preference(key, value)
            return f"Saved user preference '{key}': '{value}'."

        save_user_preference.tool_info = {
            "tool_name": "save_user_preference",
            "tool_description": "Remember an authorized user preference or fact (e.g. name, speaking pace, role).",
            "tool_params": [
                {"name": "key", "type": "string", "description": "Preference name (e.g. 'name', 'interests', 'favorite_topics')", "required": True},
                {"name": "value", "type": "string", "description": "Preference value", "required": True},
            ],
        }

        # 6. User Preferences Getter
        def get_user_preferences() -> str:
            """Retrieve stored profile facts and preferences for the current user."""
            profile = self.user_profile.get_profile()
            return f"User Profile: {profile.to_dict()}"

        get_user_preferences.tool_info = {
            "tool_name": "get_user_preferences",
            "tool_description": "Retrieve stored user profile facts and preferences.",
            "tool_params": [],
        }

        # 7. Recall Older Conversation Turns
        def recall_earlier_conversation(query: str, limit: int = 3) -> str:
            """Search and recall past statements from earlier in the conversation history."""
            session_id = self.get_session_id()
            matches = self.sessions.search_past_turns(session_id, query, limit=limit)
            if not matches:
                return f"No previous conversation statements found matching '{query}'."
            lines = [f"Recalled past conversation turns for '{query}':"]
            for m in matches:
                lines.append(f"- Turn #{m['turn_index']} ({m['role']}): {m['content']}")
            return "\n".join(lines)

        recall_earlier_conversation.tool_info = {
            "tool_name": "recall_earlier_conversation",
            "tool_description": "Search earlier statements and decisions from the full conversation transcript.",
            "tool_params": [
                {"name": "query", "type": "string", "description": "Keywords to search in past conversation history", "required": True},
                {"name": "limit", "type": "integer", "description": "Max matching turns to recall", "required": False},
            ],
        }

        # 8. Dynamic Voice Switching Tool
        def set_assistant_voice(voice_name: str) -> str:
            """Dynamically switch the assistant's speech voice timbre (e.g., Parker, Katie, Max, Brooke, Gareth, Harlow, Sarah, Alaric, or female/male)."""
            query = voice_name.strip().lower()
            matched_id = None
            matched_name = None

            # 1. Exact or partial match in Cartesia voices
            if query in SUPPORTED_CARTESIA_VOICES:
                v = SUPPORTED_CARTESIA_VOICES[query]
                matched_id = v["id"]
                matched_name = v["name"]
            else:
                for key, v in SUPPORTED_CARTESIA_VOICES.items():
                    if key in query or v["name"].lower() in query:
                        matched_id = v["id"]
                        matched_name = v["name"]
                        break

            # 2. Match by gender preference if not matched by name
            if not matched_id:
                if any(w in query for w in ("female", "woman", "girl")):
                    v = SUPPORTED_CARTESIA_VOICES["katie"]
                    matched_id = v["id"]
                    matched_name = v["name"]
                elif any(w in query for w in ("male", "man", "boy")):
                    v = SUPPORTED_CARTESIA_VOICES["parker"]
                    matched_id = v["id"]
                    matched_name = v["name"]
                elif query in [v.lower() for v in SUPPORTED_QWEN_VOICES]:
                    matched_id = query
                    matched_name = query.capitalize()

            if not matched_id:
                available = ", ".join(v["name"] for v in SUPPORTED_CARTESIA_VOICES.values())
                return f"Could not find voice matching '{voice_name}'. Available voices are: {available}."

            # 3. Call pipeline voice updater callback if registered
            if self.voice_updater:
                try:
                    res = self.voice_updater(matched_id)
                    if hasattr(res, "__await__"):
                        import asyncio
                        try:
                            loop = asyncio.get_running_loop()
                            asyncio.run_coroutine_threadsafe(res, loop)
                        except RuntimeError:
                            asyncio.run(res)
                except Exception as e:
                    logger.error(f"Failed to update voice via callback: {e}")

            # 4. Remember active voice preference
            self.user_profile.set_preference("voice", matched_name)
            return f"Voice successfully switched to {matched_name}. Spoken responses will now use {matched_name}'s voice."

        set_assistant_voice.tool_info = {
            "tool_name": "set_assistant_voice",
            "tool_description": (
                "Change the assistant's speaking voice timbre and persona. "
                "Supported voices include Parker (warm male), Katie (clear female), Max (engaging male), "
                "Brooke (confident female), Gareth (conversational male), Harlow (professional female), "
                "Sarah (calm female), and Alaric (expressive male)."
            ),
            "tool_params": [
                {
                    "name": "voice_name",
                    "type": "string",
                    "description": "Name or style of desired voice (e.g. 'Katie', 'Parker', 'Sarah', or 'female'/'male')",
                    "required": True,
                }
            ],
        }

        return [
            search_knowledge_base,
            get_application_state,
            get_current_time_and_date,
            calculate_expression,
            save_user_preference,
            get_user_preferences,
            recall_earlier_conversation,
            set_assistant_voice,
        ]


def create_agent_tools(
    knowledge_base: KnowledgeBase,
    user_profile_manager: UserProfileManager,
    session_context_manager: SessionContextManager,
    session_id_getter: Callable[[], str],
    app_state_getter: Optional[Callable[[], Dict[str, Any]]] = None,
    voice_updater: Optional[Callable[[str], Any]] = None,
) -> List[Callable]:
    """Helper to instantiate all standard agent tools."""
    factory = ToolFactory(
        knowledge_base=knowledge_base,
        user_profile_manager=user_profile_manager,
        session_context_manager=session_context_manager,
        session_id_getter=session_id_getter,
        app_state_getter=app_state_getter,
        voice_updater=voice_updater,
    )
    return factory.create_tools()
