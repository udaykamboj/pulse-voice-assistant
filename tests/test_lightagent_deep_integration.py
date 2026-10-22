"""Targeted integration tests verifying deep LightAgent integration, native abstractions,
MemoryProtocol compliance, dynamic voice switching, and Voice Orb Co-Pilot capabilities.
"""

import asyncio
import os
import unittest
from unittest.mock import MagicMock

from LightAgent import LightAgent
from LightAgent.cancellation import CancellationToken
from LightAgent.capabilities import CapabilityScope
from LightAgent.guardrails import GuardrailDecision, privacy_input_guardrail
from LightAgent.protocol import MemoryProtocol

from src.agent.context_manager import SessionContextManager, UserProfileManager
from src.agent.knowledge_base import KnowledgeBase
from src.agent.lightagent_service import LightAgentVoiceService
from src.agent.skills import init_skills
from src.agent.tools import ToolFactory, create_agent_tools


class TestLightAgentDeepIntegration(unittest.TestCase):
    """Deep integration validation for native LightAgent capabilities."""

    def setUp(self):
        self.kb = KnowledgeBase("data/test_deep_kb.db")
        self.user_profile = UserProfileManager("data/test_deep_profile.json")
        self.sessions = SessionContextManager("data/test_deep_sessions.db")

    def tearDown(self):
        for path in ["data/test_deep_kb.db", "data/test_deep_profile.json", "data/test_deep_sessions.db"]:
            if os.path.exists(path):
                try:
                    os.remove(path)
                except Exception:
                    pass

    def test_memory_protocol_implementation(self):
        """Verify UserProfileManager conforms to LightAgent MemoryProtocol."""
        self.user_profile.set_name("Commander Shepard")
        self.user_profile.set_preference("tone", "calm and authoritative")
        self.user_profile.set_fact("location", "Normandy Bridge")

        # Conforms to MemoryProtocol method signatures
        self.assertTrue(callable(getattr(self.user_profile, "retrieve", None)))
        self.assertTrue(callable(getattr(self.user_profile, "store", None)))

        # Test retrieve
        memories = self.user_profile.retrieve(query="who am I", user_id="test_user")
        self.assertIn("results", memories)
        mem_texts = [m["memory"] for m in memories["results"]]
        self.assertTrue(any("Commander Shepard" in t for t in mem_texts))
        self.assertTrue(any("calm and authoritative" in t for t in mem_texts))

        # Test store
        stored = self.user_profile.store("My name is John Connor", user_id="test_user")
        self.assertTrue(stored)
        self.assertEqual(self.user_profile.get_profile().name, "John Connor")

    def test_native_memory_provider_adapter_registration(self):
        """Verify passing memory registers MemoryProviderAdapter in CapabilityRegistry."""
        self.user_profile.set_name("Alice")
        agent = LightAgent(
            name="DeepAgent",
            model="openai/gpt-oss-20b",
            api_key="test-key",
            memory=self.user_profile,
            session_store=self.sessions.session_store,
        )

        caps = [c["name"] for c in agent.capability_registry.list()]
        self.assertIn("memory", caps)
        self.assertIn("tools", caps)

        # Check native _add_memory_context
        query_with_mem = agent._add_memory_context("What is my status?", "user_1")
        self.assertIn("Alice", query_with_mem)
        self.assertIn("User preferred tone", query_with_mem)

    def test_rag_capability_provider_registration(self):
        """Verify SQLite FTS5 RAG provider mounts as a native LightAgent capability."""
        service = LightAgentVoiceService(
            api_key="test-key",
            knowledge_base=self.kb,
            user_profile_manager=self.user_profile,
            session_context_manager=self.sessions,
        )
        caps = [c["name"] for c in service.agent.capability_registry.list()]
        self.assertIn("sqlite-fts5-rag", caps)
        self.assertIn("memory", caps)
        self.assertIn("tools", caps)

    def test_native_privacy_guardrail(self):
        """Verify native privacy guardrail filters credential leaks and allows clean speech."""
        guardrail = privacy_input_guardrail()
        clean_decision = guardrail("Hello assistant, can you switch to Katie's voice?", {})
        self.assertTrue(clean_decision.allowed)

        leak_decision = guardrail("Here is my secret api_key: sk-1234567890abcdef", {})
        self.assertFalse(leak_decision.allowed)

    def test_voice_switching_tool(self):
        """Verify set_assistant_voice matches voice names, handles gender queries, and calls updater."""
        switched_voices = []

        def mock_voice_updater(voice_id: str):
            switched_voices.append(voice_id)

        tf = ToolFactory(
            knowledge_base=self.kb,
            user_profile_manager=self.user_profile,
            session_context_manager=self.sessions,
            session_id_getter=lambda: "test_session",
            voice_updater=mock_voice_updater,
        )
        tools = {t.tool_info["tool_name"]: t for t in tf.create_tools()}
        self.assertIn("set_assistant_voice", tools)

        # Switch to Katie by name
        res = tools["set_assistant_voice"]("Katie")
        self.assertIn("switched to Katie", res)
        self.assertEqual(len(switched_voices), 1)
        self.assertEqual(switched_voices[0], "f786b574-daa5-4673-aa0c-cbe3e8534c02")

        # Switch to female voice by gender request
        res = tools["set_assistant_voice"]("a clear female voice")
        self.assertIn("switched to Katie", res)

        # Switch to male voice by gender request
        res = tools["set_assistant_voice"]("a warm male voice")
        self.assertIn("switched to Parker", res)
        self.assertEqual(switched_voices[-1], "30894953-bcce-41fe-892c-15ce19c843ff")

        # Switch to Alaric by name
        res = tools["set_assistant_voice"]("Alaric")
        self.assertIn("switched to Alaric", res)
        self.assertEqual(switched_voices[-1], "87748186-23bb-4158-a1eb-332911b0b708")

    def test_native_skills_auto_discovery_and_tools(self):
        """Verify LightAgent discovers skills and registers system skill tools."""
        skills_mgr = init_skills("skills")
        discovered_names = list(skills_mgr.skills.keys())
        self.assertIn("voice_interface_copilot", discovered_names)
        self.assertIn("voice_diagnostics", discovered_names)
        self.assertIn("knowledge_assistant", discovered_names)

        service = LightAgentVoiceService(
            api_key="test-key",
            skills_dir="skills",
            knowledge_base=self.kb,
            user_profile_manager=self.user_profile,
            session_context_manager=self.sessions,
        )
        loaded_tool_names = list(service.agent.loaded_tools.keys())
        self.assertIn("list_skills", loaded_tool_names)
        self.assertIn("activate_skill", loaded_tool_names)
        self.assertIn("set_assistant_voice", loaded_tool_names)
        self.assertIn("calculate_expression", loaded_tool_names)
        self.assertIn("get_application_state", loaded_tool_names)

    def test_cooperative_cancellation(self):
        """Verify CancellationToken cancels active generation and halts execution."""
        token = CancellationToken()
        self.assertFalse(token.cancelled)
        token.cancel(reason="user_barge_in")
        self.assertTrue(token.cancelled)
        self.assertEqual(token.reason, "user_barge_in")


if __name__ == "__main__":
    unittest.main()
