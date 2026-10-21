"""LightAgent Voice Service: Pipecat FrameProcessor integrating LightAgent reasoning with real-time audio pipeline.

Combines:
- LightAgent as the core reasoning, tool execution, session management, and skill orchestrator.
- Pipecat real-time frame transport, VAD turn detection, TTS speech synthesis, and cancellation.
- Dynamic context compaction, user profile facts, SQLite FTS5 knowledge retrieval, and cooperative barge-in cancellation.
"""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional
from loguru import logger
from openai import APIStatusError, AuthenticationError

from pipecat.frames.frames import (
    ErrorFrame,
    Frame,
    InterruptionFrame,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    TextFrame,
)
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.llm_service import LLMService

from LightAgent import LightAgent
from LightAgent.cancellation import CancellationToken

from .context_manager import SessionContextManager, UserProfileManager
from .knowledge_base import KnowledgeBase
from .skills import init_skills
from .tools import ToolFactory


class LightAgentVoiceService(LLMService):
    """Pipecat FrameProcessor powered by LightAgent reasoning and memory architecture."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://openrouter.ai/api/v1",
        model: str = "openai/gpt-oss-20b",
        system_prompt: str = "",
        session_id: str = "default_session",
        user_id: str = "default_user",
        knowledge_base: Optional[KnowledgeBase] = None,
        user_profile_manager: Optional[UserProfileManager] = None,
        session_context_manager: Optional[SessionContextManager] = None,
        app_state_getter: Optional[Callable[[], Dict[str, Any]]] = None,
        skills_dir: str = "skills",
        enable_fast_path: bool = True,
        **kwargs: Any,
    ):
        super().__init__(**kwargs)
        self._raw_api_key = (api_key or "").strip()
        self.base_url = base_url
        self.model = model
        self.system_prompt = system_prompt or (
            "You are an English-speaking real-time AI voice assistant. "
            "Always respond strictly in clear, natural, spoken English. "
            "Keep your responses concise, conversational, and direct—ideally 1 to 2 sentences. "
            "Never output meta-commentary, markdown, bold text, emojis, or bullet points, "
            "as your output is spoken directly aloud to the user."
        )
        self.session_id = session_id
        self.user_id = user_id
        self.enable_fast_path = enable_fast_path
        self.skills_dir = skills_dir
        self._full_model_name = model

        # 1. Memory and Context Managers
        self.kb = knowledge_base or KnowledgeBase()
        self.user_profile = user_profile_manager or UserProfileManager()
        self.sessions = session_context_manager or SessionContextManager()
        self.app_state_getter = app_state_getter

        # 2. Tool Construction
        self.tool_factory = ToolFactory(
            knowledge_base=self.kb,
            user_profile_manager=self.user_profile,
            session_context_manager=self.sessions,
            session_id_getter=lambda: self.session_id,
            app_state_getter=self.app_state_getter,
        )
        self._tools = self.tool_factory.create_tools()

        # 3. Active Turn State & Cooperative Cancellation
        self._current_cancellation_token: Optional[CancellationToken] = None
        self._current_worker_task: Optional[asyncio.Task] = None
        self._turn_in_progress = False

        # 4. Instantiate LightAgent Core
        self._init_agent()
        logger.info(
            f"LightAgentVoiceService initialized (model='{self.model}', "
            f"tools={len(self._tools)}, session='{self.session_id}')"
        )

    def _init_agent(self) -> None:
        """Initialize or re-initialize the LightAgent instance."""
        effective_key = self._raw_api_key if self.has_valid_key() else "placeholder_openrouter_key"
        self.agent = LightAgent(
            name="Assistant",
            role="Conversational Voice Assistant",
            model=self.model,
            api_key=effective_key,
            base_url=self.base_url,
            instructions=self.system_prompt,
            tools=self._tools,
            session_store=self.sessions.session_store,
            skills_directories=[self.skills_dir] if os.path.exists(self.skills_dir) else None,
            auto_discover_skills=True,
            context_budget=self.sessions.context_budget,
            context_compactor=self.sessions.compactor,
        )

    def has_valid_key(self) -> bool:
        """Check whether a non-placeholder API key is configured."""
        return bool(
            self._raw_api_key
            and self._raw_api_key not in (
                "your_openrouter_api_key_here",
                "placeholder_openrouter_key",
                "unconfigured_key",
            )
        )

    def set_api_key(self, new_key: str) -> None:
        """Update API key at runtime."""
        self._raw_api_key = (new_key or "").strip()
        self._init_agent()
        logger.info(f"LightAgentVoiceService: API key updated (length={len(self._raw_api_key)})")

    def set_session_id(self, session_id: str) -> None:
        """Set the active session ID for context and memory persistence."""
        self.session_id = session_id
        logger.info(f"LightAgentVoiceService: Session ID switched to '{session_id}'")

    def get_session_id(self) -> str:
        return self.session_id

    def get_full_model_name(self) -> str:
        return self._full_model_name

    def set_full_model_name(self, name: str) -> None:
        self._full_model_name = name

    async def _handle_interruptions(self, frame: InterruptionFrame) -> None:
        """Handle cooperative user interruption (barge-in)."""
        logger.info("LightAgentVoiceService: Interruption received; cancelling active generation...")
        if self._current_cancellation_token and not self._current_cancellation_token.cancelled:
            self._current_cancellation_token.cancel("barge_in")

        if self._current_worker_task and not self._current_worker_task.done():
            self._current_worker_task.cancel()

        self._turn_in_progress = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        """Process incoming frames for LLM completion requests."""
        await super().process_frame(frame, direction)

        if isinstance(frame, InterruptionFrame):
            await self._handle_interruptions(frame)
            await self.push_frame(frame, direction)

        elif isinstance(frame, LLMContextFrame):
            try:
                await self.push_frame(LLMFullResponseStartFrame())
                await self.start_processing_metrics()
                await self._process_context(frame.context)
            except Exception as e:
                logger.error(f"LightAgentVoiceService: Error during processing: {e}")
                await self.push_frame(
                    TextFrame(text="An error occurred while processing your request. Please try again.")
                )
            finally:
                await self.stop_processing_metrics()
                await self.push_frame(LLMFullResponseEndFrame())

        else:
            await self.push_frame(frame, direction)

    async def _process_context(self, context: LLMContext) -> None:
        """Execute reasoning and token streaming using LightAgent."""
        # 1. Verify API Key
        if not self.has_valid_key():
            logger.warning("LightAgentVoiceService: OpenRouter API key not configured.")
            notice = (
                "I heard you! To receive live AI completions from OpenRouter, please configure your "
                "OPENROUTER_API_KEY in the settings menu or in your environment file."
            )
            await self.push_frame(LLMTextFrame(text=notice))
            return

        # 2. Extract latest user query from context
        user_query = ""
        for msg in reversed(context.get_messages()):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, str):
                    user_query = content.strip()
                elif isinstance(content, list):
                    text_parts = [
                        p.get("text", "")
                        for p in content
                        if isinstance(p, dict) and p.get("type") == "text"
                    ]
                    user_query = " ".join(text_parts).strip()
                break

        if not user_query:
            logger.debug("LightAgentVoiceService: No user query found in context.")
            return

        logger.info(f"LightAgentVoiceService: Processing user turn: '{user_query}'")

        # 3. Fast-Path Context Assembly (Deterministic Lookups without redundant LLM planning)
        instruction_blocks = [self.system_prompt.strip()]

        # User Profile & Preferences
        user_profile_prompt = self.user_profile.to_context_prompt()
        if user_profile_prompt:
            instruction_blocks.append(user_profile_prompt)

        # Reference Knowledge Retrieval
        if self.enable_fast_path:
            kb_context = self.kb.get_relevant_context(user_query, limit=2)
            if kb_context:
                instruction_blocks.append(kb_context)
                logger.debug(f"KnowledgeBase: Injected {len(kb_context)} chars of reference context.")

        self.agent.instructions = "\n\n".join(instruction_blocks)

        # 4. Initialize Cooperative Cancellation Token
        token = CancellationToken()
        self._current_cancellation_token = token
        self._turn_in_progress = True

        # 5. Execute LightAgent in background thread with async token queue
        queue: asyncio.Queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def run_agent_sync() -> None:
            try:
                run_metadata = {
                    "extra_body": {
                        "reasoning": {"effort": "low", "exclude": True},
                        "provider": {"order": ["Groq"], "allow_fallbacks": True},
                    }
                }
                stream_gen = self.agent.run(
                    query=user_query,
                    stream=True,
                    session_id=self.session_id,
                    user_id=self.user_id,
                    metadata=run_metadata,
                    cancellation_token=token,
                )
                for chunk in stream_gen:
                    if token.cancelled:
                        break
                    loop.call_soon_threadsafe(queue.put_nowait, chunk)
                loop.call_soon_threadsafe(queue.put_nowait, None)
            except Exception as exc:
                loop.call_soon_threadsafe(queue.put_nowait, exc)

        self._current_worker_task = asyncio.create_task(asyncio.to_thread(run_agent_sync))

        await self.start_ttfb_metrics()

        # 6. Stream tokens to downstream pipeline (Speech Bridge -> Cartesia TTS)
        first_token_received = False
        in_think_block = False

        try:
            while True:
                if token.cancelled:
                    logger.info("LightAgentVoiceService: Stream interrupted by user.")
                    break

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=25.0)
                except asyncio.TimeoutError:
                    logger.warning("LightAgentVoiceService: Token stream timed out.")
                    break

                if item is None:
                    # End of stream
                    break

                if isinstance(item, Exception):
                    raise item

                # Extract chunk content
                choice = item.choices[0] if getattr(item, "choices", None) else None
                if not choice or not choice.delta:
                    continue

                content = choice.delta.content
                if not content:
                    continue

                # Filter reasoning/scratchpad tags (<think>...</think>)
                if in_think_block:
                    if "</think>" in content:
                        in_think_block = False
                        content = content.split("</think>", 1)[1]
                    else:
                        continue

                if "<think>" in content:
                    if "</think>" in content:
                        parts = content.split("<think>", 1)
                        before = parts[0]
                        after = parts[1].split("</think>", 1)[1]
                        content = before + after
                    else:
                        in_think_block = True
                        content = content.split("<think>", 1)[0]

                if content:
                    if not first_token_received:
                        await self.stop_ttfb_metrics()
                        first_token_received = True

                    # Push token incrementally to pipeline
                    await self.push_frame(LLMTextFrame(text=content))

        except AuthenticationError as e:
            logger.error(f"OpenRouter Authentication Error: {e}")
            await self.push_frame(
                LLMTextFrame(text="OpenRouter authentication failed. Please verify your API key in the settings.")
            )
        except APIStatusError as e:
            logger.error(f"OpenRouter API Status Error ({e.status_code}): {e}")
            await self.push_frame(
                LLMTextFrame(text="The model service encountered an error processing the request.")
            )
        except asyncio.CancelledError:
            logger.debug("LightAgentVoiceService: Consumer task cancelled.")
        except Exception as e:
            logger.error(f"LightAgentVoiceService streaming error: {e}")
            if not first_token_received:
                await self.push_frame(
                    LLMTextFrame(text="I experienced an issue generating a response. Please try again.")
                )
        finally:
            self._turn_in_progress = False
            if self._current_worker_task and not self._current_worker_task.done():
                self._current_worker_task.cancel()
