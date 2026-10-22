"""Comprehensive test suite for the Pipecat + LightAgent Hybrid Voice Assistant.

Covers:
1. User profile and authorized facts persistence.
2. SQLite FTS5 knowledge base retrieval, provenance, and fast-path filtering.
3. Event-sourced session history, compaction, and past turn recall.
4. Tool execution and validation (calculator, clock, app state, preferences, recall).
5. Modular skill discovery and instructions loading.
6. LightAgentVoiceService frame processing, streaming, and barge-in cancellation.
7. Dual-mode pipeline assembly (hybrid vs baseline).
"""

import asyncio
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from pipecat.frames.frames import (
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

from src.agent.context_manager import SessionContextManager, UserProfileManager
from src.agent.knowledge_base import KnowledgeBase
from src.agent.skills import init_skills
from src.agent.tools import ToolFactory, create_agent_tools
from src.agent.lightagent_service import LightAgentVoiceService
from src.config import AssistantConfig
from src.pipeline import create_voice_pipeline
from src.web.browser_transport import BrowserTransport


class TestUserProfile(unittest.TestCase):
    """Test user profile facts, preferences, and prompt injection."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.profile_path = os.path.join(self.test_dir, "test_user_profile.json")
        self.upm = UserProfileManager(self.profile_path)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_save_and_retrieve_facts(self):
        self.upm.set_fact("preferred_name", "Alex")
        self.upm.set_fact("role", "Audio Engineer")
        self.assertEqual(self.upm.get_fact("preferred_name"), "Alex")
        self.assertEqual(self.upm.get_fact("role"), "Audio Engineer")

    def test_save_and_retrieve_preferences(self):
        self.upm.set_preference("speaking_speed", "fast")
        self.assertEqual(self.upm.get_preference("speaking_speed"), "fast")

    def test_persistence_across_instances(self):
        self.upm.set_name("Jordan")
        self.upm.set_preference("theme", "dark")

        # Reload from disk
        reloaded = UserProfileManager(self.profile_path)
        self.assertEqual(reloaded.get_profile().name, "Jordan")
        self.assertEqual(reloaded.get_preference("theme"), "dark")

    def test_context_prompt_formatting(self):
        self.upm.set_name("Taylor")
        self.upm.set_fact("project", "Voice Refactor")
        prompt = self.upm.to_context_prompt()
        self.assertIn("Taylor", prompt)
        self.assertIn("Voice Refactor", prompt)


class TestKnowledgeBase(unittest.TestCase):
    """Test SQLite FTS5 lexical retrieval and fast-path determination."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.test_dir, "test_kb.db")
        self.kb = KnowledgeBase(self.db_path)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_seed_docs_present(self):
        results = self.kb.search("architecture")
        self.assertTrue(len(results) > 0)
        self.assertIn("Pipecat", results[0].content)
        self.assertTrue(bool(results[0].source))

    def test_custom_document_ingestion(self):
        doc_id = self.kb.add_document(
            title="Custom Guideline",
            content="Always verify user credentials prior to initiating refund procedures.",
            source="docs/compliance.md",
        )
        self.assertTrue(bool(doc_id))
        res = self.kb.search("credentials refund")
        self.assertTrue(len(res) > 0)
        self.assertEqual(res[0].title, "Custom Guideline")
        self.assertEqual(res[0].source, "docs/compliance.md")

    def test_fast_path_filtering(self):
        # Conversational greeting should yield empty context (fast path)
        greeting_ctx = self.kb.get_relevant_context("Hello there, how are you today?")
        self.assertEqual(greeting_ctx, "")

        # Technical/domain query should yield relevant reference documentation
        tech_ctx = self.kb.get_relevant_context("What is the audio microphone configuration?")
        self.assertIn("Verified Reference Knowledge", tech_ctx)
        self.assertIn("16kHz", tech_ctx)


class TestSessionMemory(unittest.TestCase):
    """Test event-sourced session history, compaction, and past turn recall."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.test_dir, "test_sessions.db")
        self.scm = SessionContextManager(self.db_path, max_recent_messages=4, max_context_tokens=1000)

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_record_and_retrieve_history(self):
        session_id = "test_sess_001"
        self.scm.record_user_turn(session_id, "My favorite color is cyan.")
        self.scm.record_assistant_turn(session_id, "I will remember that you like cyan.")

        history = self.scm.get_full_history(session_id)
        self.assertEqual(len(history), 2)
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(history[0]["content"], "My favorite color is cyan.")
        self.assertEqual(history[1]["role"], "assistant")

    def test_search_past_turns(self):
        session_id = "test_sess_002"
        self.scm.record_user_turn(session_id, "Set meeting with David at 3pm.")
        self.scm.record_assistant_turn(session_id, "Meeting with David scheduled for 3pm.")
        self.scm.record_user_turn(session_id, "What is the weather outside?")
        self.scm.record_assistant_turn(session_id, "It is partly cloudy and 68 degrees.")

        matches = self.scm.search_past_turns(session_id, "David")
        self.assertEqual(len(matches), 2)
        self.assertIn("David", matches[0]["content"])

    def test_projected_context_budget(self):
        session_id = "test_sess_003"
        for i in range(10):
            self.scm.record_user_turn(session_id, f"User statement number {i}")
            self.scm.record_assistant_turn(session_id, f"Assistant reply number {i}")

        projected = self.scm.get_projected_context(
            session_id=session_id,
            system_prompt="You are a voice assistant.",
        )
        self.assertTrue(len(projected) > 0)
        self.assertEqual(projected[0]["role"], "system")


class TestAgentTools(unittest.TestCase):
    """Test validation, mathematical calculation, time, and application state tools."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.kb = KnowledgeBase(os.path.join(self.test_dir, "kb.db"))
        self.upm = UserProfileManager(os.path.join(self.test_dir, "user.json"))
        self.scm = SessionContextManager(os.path.join(self.test_dir, "sessions.db"))

        self.current_state = {"voice": "Katie", "status": "active"}
        self.factory = ToolFactory(
            knowledge_base=self.kb,
            user_profile_manager=self.upm,
            session_context_manager=self.scm,
            session_id_getter=lambda: "tool_test_sess",
            app_state_getter=lambda: dict(self.current_state),
        )
        self.tools_map = {t.__name__: t for t in self.factory.create_tools()}

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_calculate_expression_arithmetic(self):
        calc = self.tools_map["calculate_expression"]
        self.assertEqual(calc("25 * 4"), "25 * 4 = 100")
        self.assertEqual(calc("(12 + 8) / 4"), "(12 + 8) / 4 = 5")
        self.assertEqual(calc("sqrt(144) + 10"), "sqrt(144) + 10 = 22")

    def test_calculate_expression_safety(self):
        calc = self.tools_map["calculate_expression"]
        result = calc("__import__('os').system('ls')")
        self.assertIn("Calculation error", result)

    def test_get_current_time_and_date(self):
        clock = self.tools_map["get_current_time_and_date"]
        res = clock("UTC")
        self.assertIn("Current time (UTC)", res)

    def test_get_application_state(self):
        state_tool = self.tools_map["get_application_state"]
        res = state_tool()
        self.assertIn("Katie", res)
        self.assertIn("tool_test_sess", res)

    def test_save_and_get_user_preferences(self):
        save_pref = self.tools_map["save_user_preference"]
        get_prefs = self.tools_map["get_user_preferences"]

        save_res = save_pref("language", "English")
        self.assertIn("Saved user preference", save_res)

        prefs_res = get_prefs()
        self.assertIn("English", prefs_res)

    def test_recall_earlier_conversation(self):
        self.scm.record_user_turn("tool_test_sess", "My secret code is 98765.")
        recall = self.tools_map["recall_earlier_conversation"]

        res = recall("secret code")
        self.assertIn("98765", res)


class TestSkillsDiscovery(unittest.TestCase):
    """Test LightAgent SkillManager integration and SKILL.md resources."""

    def test_skills_initialization(self):
        manager = init_skills("skills")
        self.assertIsNotNone(manager)
        skill_names = [s.name for s in manager.skills.values()]
        self.assertIn("voice_diagnostics", skill_names)
        self.assertIn("knowledge_assistant", skill_names)


class TestLightAgentVoiceService(unittest.IsolatedAsyncioTestCase):
    """Test Pipecat LLMService integration, streaming frame generation, and interruption handling."""

    async def asyncSetUp(self):
        self.test_dir = tempfile.mkdtemp()
        self.kb = KnowledgeBase(os.path.join(self.test_dir, "kb.db"))
        self.upm = UserProfileManager(os.path.join(self.test_dir, "user.json"))
        self.scm = SessionContextManager(os.path.join(self.test_dir, "sessions.db"))

        self.service = LightAgentVoiceService(
            api_key="sk-test-mock-key-12345678",
            model="nvidia/nemotron-3.5-lightning:free",
            session_id="service_test_sess",
            knowledge_base=self.kb,
            user_profile_manager=self.upm,
            session_context_manager=self.scm,
            app_state_getter=lambda: {"mode": "test"},
        )

    async def asyncTearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_has_valid_key(self):
        self.assertTrue(self.service.has_valid_key())
        self.service.set_api_key("placeholder_openrouter_key")
        self.assertFalse(self.service.has_valid_key())

    async def test_interruption_cooperative_cancellation(self):
        # Create a mock cancellation token and trigger interruption
        from LightAgent.cancellation import CancellationToken
        token = CancellationToken()
        self.service._current_cancellation_token = token

        interruption_frame = InterruptionFrame()
        await self.service._handle_interruptions(interruption_frame)

        self.assertTrue(token.cancelled)
        self.assertEqual(token.reason, "barge_in")

    async def test_missing_api_key_emits_spoken_notice(self):
        self.service.set_api_key("")
        context = LLMContext([{"role": "user", "content": "Hello!"}])
        frame = LLMContextFrame(context)

        pushed_frames: list[Frame] = []
        async def mock_push_frame(f, direction=FrameDirection.DOWNSTREAM):
            pushed_frames.append(f)

        self.service.push_frame = mock_push_frame
        await self.service.process_frame(frame, FrameDirection.DOWNSTREAM)

        # Verify start, notice text, and end frames were emitted
        frame_types = [type(f) for f in pushed_frames]
        self.assertIn(LLMFullResponseStartFrame, frame_types)
        self.assertIn(LLMFullResponseEndFrame, frame_types)

        text_frames = [f for f in pushed_frames if isinstance(f, (LLMTextFrame, TextFrame))]
        self.assertTrue(len(text_frames) > 0)
        self.assertIn("OPENROUTER_API_KEY", text_frames[0].text)


class TestPipelineAssembly(unittest.TestCase):
    """Test end-to-end pipeline creation under hybrid and baseline modes."""

    def test_hybrid_pipeline_instantiation(self):
        config = AssistantConfig(agent_mode="hybrid", openrouter_api_key="sk-test-key")
        mock_ws = AsyncMock()
        transport = BrowserTransport(mock_ws, sample_rate_out=config.output_sample_rate)

        worker, context = create_voice_pipeline(
            transport=transport,
            config=config,
            session_id="pipeline_test_sess",
        )
        llm = getattr(worker, "_llm_service", None)
        from src.agent.pulse_service import PulseVoiceService
        self.assertIsInstance(llm, PulseVoiceService)
        self.assertIsNone(llm.pulse.agent.memory)
        self.assertFalse(llm.pulse.agent.skill_manager.skills)
        tts = getattr(worker, "_tts_service")
        if config.tts_engine == "cartesia":
            self.assertTrue(tts._is_streaming_tokens)
            self.assertEqual(tts._max_buffer_delay_ms, 0)

    def test_baseline_pipeline_instantiation(self):
        config = AssistantConfig(agent_mode="baseline", openrouter_api_key="sk-test-key")
        mock_ws = AsyncMock()
        transport = BrowserTransport(mock_ws, sample_rate_out=config.output_sample_rate)

        worker, context = create_voice_pipeline(
            transport=transport,
            config=config,
            session_id="pipeline_test_sess",
        )
        from src.services.openrouter_llm_service import OpenRouterLLMService
        llm = getattr(worker, "_llm_service", None)
        self.assertIsInstance(llm, OpenRouterLLMService)


if __name__ == "__main__":
    unittest.main()
