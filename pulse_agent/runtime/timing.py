from dataclasses import dataclass, field
from contextlib import contextmanager
import math
import statistics
import time


def summary(values):
    values = sorted(values)
    if not values:
        return {"n": 0, "p50": None, "p95": None, "max": None, "variance": None}
    return {"n": len(values), "p50": statistics.median(values),
            "p95": values[math.ceil(.95 * len(values)) - 1], "max": max(values),
            "variance": statistics.pvariance(values)}


@dataclass
class Timings:
    origin_ns: int = field(default_factory=time.perf_counter_ns)
    stages: dict = field(default_factory=dict)
    marks: dict = field(default_factory=dict)

    def mark(self, name):
        self.marks.setdefault(name, time.perf_counter_ns())

    def elapsed(self, name):
        return (self.marks[name] - self.origin_ns) / 1e6 if name in self.marks else None

    @contextmanager
    def stage(self, name):
        start = time.perf_counter_ns()
        try:
            yield
        finally:
            self.stages.setdefault(name, []).append((time.perf_counter_ns() - start) / 1e6)

    def export(self):
        return {"origin_monotonic_ns": self.origin_ns, "marks_monotonic_ns": self.marks,
                "stage_ms": self.stages,
                "stand_ins": {"stt_final_ms": 200, "tts_first_audio_ms": 200,
                              "kind": "fixed_assumption_not_measured"},
                "estimated_end_speech_to_audio_ms": (400 + self.elapsed("first_model_sentence")) if "first_model_sentence" in self.marks else None,
                "estimated_fallback_audio_ms": (400 + self.elapsed("first_fallback_sentence")) if "first_fallback_sentence" in self.marks else None,
                "actual_end_speech_to_audio_ms": None}
