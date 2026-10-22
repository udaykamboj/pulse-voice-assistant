"""Optional startup warm-up, isolated from every person's session/history."""
from dataclasses import replace
import time
from pulse_agent.agent import PulseAgent
from pulse_agent.storage.retention import ActiveSession
from pulse_agent.context.schema import TurnContext


def warm_start(settings, provider, knowledge, timeline):
    started = time.perf_counter_ns()
    session = ActiveSession(owner="synthetic_startup_warmup")
    try:
        agent = PulseAgent(replace(settings, max_tokens=16, timeout=5), provider.fork(), knowledge, session, timeline)
        session.agent = agent
        # The verified lifecycle hook restores tool_choice=none after native defaults.
        events = list(agent.stream("Synthetic startup connection warm-up. Reply briefly that you are ready.",
                                   TurnContext(),
                                   request_options={"tool_choice": "none"}))
        result = agent.last_result
        return {"kind": "synthetic_startup_only", "completed": not any(e["type"] == "error" for e in events),
                "duration_ms": (time.perf_counter_ns() - started) / 1e6,
                "model_ids": result["provider_model_ids"], "usage": result["usage"],
                "finish_reasons": result["finish_reasons"],
                "note": "Preloads the full Core/tool prefix; cache hits and real response speed still require measurement"}
    except Exception as error:
        return {"kind": "synthetic_startup_only", "completed": False, "error_type": type(error).__name__}
    finally:
        session.clear()
