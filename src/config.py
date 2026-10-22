"""Configuration management for the Voice Assistant."""

import os
import json
from pathlib import Path
from dataclasses import dataclass
from dotenv import load_dotenv
from pulse_agent.runtime.settings import environment

# Load variables from .env file if present
load_dotenv()


@dataclass
class AssistantConfig:
    """Settings for the real-time AI voice assistant."""

    # OpenRouter LLM Settings
    openrouter_api_key: str = environment().get("PULSE_API_KEY") or os.getenv("OPENROUTER_API_KEY", "")
    openrouter_base_url: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    # Share Pulse's explicit free-model selection; the legacy paid environment
    # value must not silently override the user's free-only requirement.
    openrouter_model: str = os.getenv("PULSE_MODEL") or json.loads(
        (Path(__file__).resolve().parents[1] / "pulse_agent/config/provider.json").read_text()
    )["model"]

    # The browser runs the actual Pulse LightAgent. Legacy 'hybrid' maps to Pulse.
    agent_mode: str = "pulse"
    enable_fast_path: bool = True

    # TTS Settings: 'cartesia' or 'qwen'
    tts_engine: str = os.getenv("TTS_ENGINE", "cartesia")

    # Cartesia Sonic TTS Settings (Ultra-low latency streaming voice)
    cartesia_api_key: str = os.getenv("CARTESIA_API_KEY", "sk_car_wJnsbTQwBoeN1r251rgwFm")
    cartesia_voice: str = os.getenv("CARTESIA_VOICE", "30894953-bcce-41fe-892c-15ce19c843ff") # Parker - Supportive Pal
    cartesia_model: str = os.getenv("CARTESIA_MODEL", "sonic-3.6")

    # Qwen3-TTS Settings (Local fallback)
    qwen_model_path: str = os.getenv("QWEN_MODEL_PATH", "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice")
    qwen_voice: str = os.getenv("QWEN_VOICE", "serena")
    qwen_device: str | None = os.getenv("QWEN_DEVICE") or None  # None for auto (mps/cuda/cpu)

    # WhisperKit: Core ML speech recognition on Apple Silicon.
    whisperkit_model: str = os.getenv("WHISPERKIT_MODEL", "openai_whisper-large-v3")
    whisperkit_preview_model: str = os.getenv("WHISPERKIT_PREVIEW_MODEL", "openai_whisper-tiny")
    whisperkit_language: str = os.getenv("WHISPERKIT_LANGUAGE", "en")
    whisperkit_binary: str | None = os.getenv("WHISPERKIT_BINARY") or None
    whisperkit_model_path: str | None = os.getenv("WHISPERKIT_MODEL_PATH") or None
    whisperkit_cache_dir: str | None = os.getenv("WHISPERKIT_CACHE_DIR") or None
    whisperkit_interim_interval: float = float(os.getenv("WHISPERKIT_INTERIM_INTERVAL", "0.25"))

    # Audio Settings
    input_sample_rate: int = 16000   # WhisperKit & Silero standard rate
    output_sample_rate: int = 24000  # Cartesia / Qwen standard rate
    audio_channels: int = 1          # Mono

    # Conversational System Prompt
    system_prompt: str = (Path(__file__).resolve().parents[1] / "pulse_agent/core/core.md").read_text()


def load_config() -> AssistantConfig:
    """Load configuration from environment."""
    return AssistantConfig()
