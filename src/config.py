"""Configuration management for the Voice Assistant."""

import os
from dataclasses import dataclass
from dotenv import load_dotenv

# Load variables from .env file if present
load_dotenv()


@dataclass
class AssistantConfig:
    """Settings for the real-time AI voice assistant."""

    # OpenRouter LLM Settings
    openrouter_api_key: str = os.getenv("OPENROUTER_API_KEY", "")
    openrouter_base_url: str = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    openrouter_model: str = os.getenv("OPENROUTER_MODEL", "openai/gpt-oss-20b")

    # Agent Architecture: 'hybrid' (Pipecat + LightAgent) or 'baseline' (Direct Pipecat)
    agent_mode: str = os.getenv("AGENT_MODE", "hybrid")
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

    # Moonshine STT Settings
    moonshine_model: str = os.getenv("MOONSHINE_MODEL", "base")
    moonshine_language: str = os.getenv("MOONSHINE_LANGUAGE", "en")

    # Audio Settings
    input_sample_rate: int = 16000   # Moonshine & Silero standard rate
    output_sample_rate: int = 24000  # Cartesia / Qwen standard rate
    audio_channels: int = 1          # Mono

    # Conversational System Prompt
    system_prompt: str = (
        "You are an English-speaking real-time AI voice assistant. "
        "Always respond strictly in clear, natural, spoken English. "
        "Keep your responses concise, conversational, and direct—ideally 1 to 2 sentences. "
        "Never output meta-commentary, self-reasoning, markdown formatting, bold text, emojis, or bullet points, "
        "as your entire output is spoken directly aloud to the user."
    )


def load_config() -> AssistantConfig:
    """Load configuration from environment."""
    return AssistantConfig()
