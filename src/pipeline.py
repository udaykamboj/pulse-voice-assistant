"""Pipeline assembly for the real-time AI voice assistant.

Connects:
- Audio Input (Microphone / WebSocket)
- Silero VAD (Sensitive voice activity detection & conversational turn-taking)
- Moonshine STT (Fast on-device speech-to-text with live interim frames)
- Speech Bridge (Immediate live streaming of words and user events to the UI)
- Context Aggregators (User/Assistant turn & context tracking)
- OpenRouter LLM (Streaming completions with MiniMax M3.1 Flash / GPT-4o-mini)
- Qwen3-TTS (Local expressive neural text-to-speech)
- Audio Output (24kHz Web Audio playback)
"""

import re
from typing import Any
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker, PipelineParams
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
    LLMAssistantAggregatorParams,
)
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.turns.user_start.vad_user_turn_start_strategy import VADUserTurnStartStrategy
from pipecat.turns.user_start.transcription_user_turn_start_strategy import TranscriptionUserTurnStartStrategy
from pipecat.turns.user_stop.speech_timeout_user_turn_stop_strategy import SpeechTimeoutUserTurnStopStrategy
from pipecat.services.moonshine.stt import MoonshineSTTService, Model as MoonshineModel
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_transport import BaseTransport
from pipecat.frames.frames import Frame, TranscriptionFrame

from src.config import AssistantConfig
from src.services.qwen_tts_service import Qwen3TTSService, Qwen3TTSSettings


# Non-speech artifacts and common hallucinations produced by seq2seq STT on noise
HALLUCINATED_NOISE_PATTERNS = {
    "", ".", "..", "...", "....", "!", "?", "-", "--", "—",
    "uh", "um", "ah", "eh", "er", "mm", "mmm", "shh", "mhm",
    "you", "thank you", "thanks", "bye", "okay", "ok",
    "yeah", "yes", "no", "huh", "oh",
}


def is_valid_speech_utterance(text: str, duration_secs: float) -> bool:
    """Validate that transcription represents genuine human speech rather than room noise."""
    cleaned = text.strip()
    if not cleaned:
        return False

    words = re.findall(r"\b[a-zA-Z0-9']+\b", cleaned)
    if not words:
        return False

    # Check for repetitive hallucination (e.g. "you you you", "the the the")
    unique_words = set(w.lower() for w in words)
    if len(words) >= 3 and len(unique_words) == 1:
        logger.info(f"RobustSTT: Filtered repetitive hallucination: '{cleaned}'")
        return False

    # If audio was very short (< 0.65s) and text is just a single filler/isolated word
    if duration_secs < 0.65 and len(words) == 1:
        single_word = words[0].lower()
        if single_word in HALLUCINATED_NOISE_PATTERNS or len(single_word) <= 2:
            logger.info(f"RobustSTT: Filtered transient noise artifact: '{cleaned}' ({duration_secs:.2f}s)")
            return False

    # Normalized text check against noise patterns for short bursts
    norm_text = " ".join(w.lower() for w in words)
    if norm_text in HALLUCINATED_NOISE_PATTERNS and duration_secs < 0.85:
        logger.info(f"RobustSTT: Filtered noise pattern: '{cleaned}' ({duration_secs:.2f}s)")
        return False

    return True


class RobustMoonshineSTTService(MoonshineSTTService):
    """Subclass of MoonshineSTTService that filters out noise hallucinations and transient non-speech artifacts."""

    async def run_stt(self, audio: bytes):
        duration_secs = len(audio) / (self.sample_rate * 2) if self.sample_rate else len(audio) / 32000.0
        async for frame in super().run_stt(audio):
            if isinstance(frame, TranscriptionFrame):
                if not is_valid_speech_utterance(frame.text, duration_secs):
                    logger.info(f"RobustSTT: Dropped invalid non-speech audio transcription: '{frame.text}' ({duration_secs:.2f}s)")
                    continue
            yield frame


def create_voice_pipeline(
    transport: BaseTransport,
    config: AssistantConfig,
    custom_tts: Qwen3TTSService | None = None,
    custom_llm: Any | None = None,
    session_id: str = "default_session",
    app_state_getter: Any | None = None,
) -> tuple[PipelineWorker, LLMContext]:
    """Build and wire the end-to-end voice assistant pipeline.

    Args:
        transport: Input/output audio transport (BrowserTransport, etc.).
        config: Assistant configuration parameters.
        custom_tts: Optional pre-initialized Qwen3TTSService.
        custom_llm: Optional pre-initialized LLM / Agent service.
        session_id: Active session identifier for context and persistence.
        app_state_getter: Optional callback returning live application state for tools.

    Returns:
        Tuple of (PipelineWorker, LLMContext).
    """
    logger.info(f"Assembling voice assistant pipeline (mode='{getattr(config, 'agent_mode', 'hybrid')}', session='{session_id}')...")

    # 1. Voice Activity Detection (VAD)
    # Calibrated for natural conversational turn-taking: requires confident human speech (0.85)
    # and sustained vocalization (420ms) so background breaths, sighing, or movement do not interrupt.
    vad_analyzer = SileroVADAnalyzer(
        sample_rate=config.input_sample_rate,
        params=VADParams(
            confidence=0.85,
            start_secs=0.42,
            stop_secs=0.75,
            min_volume=0.65,
        ),
    )
    vad_processor = VADProcessor(vad_analyzer=vad_analyzer)

    # 2. Moonshine STT (High-accuracy on-device neural ASR with hallucination rejection)
    try:
        lang_enum = Language(config.moonshine_language.lower())
    except ValueError:
        lang_enum = Language.EN

    stt_model_val = str(config.moonshine_model).lower()
    if "base" in stt_model_val:
        moonshine_model = MoonshineModel.BASE
    else:
        moonshine_model = MoonshineModel.TINY

    stt_service = RobustMoonshineSTTService(
        settings=RobustMoonshineSTTService.Settings(
            model=moonshine_model,
            language=lang_enum,
        ),
    )
    logger.info(f"Moonshine STT initialized with model='{moonshine_model.value}', lang='{config.moonshine_language}'")

    # 3. Conversation Context & Aggregators
    initial_messages = [
        {"role": "system", "content": config.system_prompt}
    ]
    context = LLMContext(messages=initial_messages)

    user_params = LLMUserAggregatorParams(
        user_turn_strategies=UserTurnStrategies(
            start=[
                # VAD starts user turn without falsely killing assistant speech on transient clicks/sighs
                VADUserTurnStartStrategy(enable_interruptions=False),
                # Only real transcribed human speech can interrupt the speaking assistant!
                TranscriptionUserTurnStartStrategy(enable_interruptions=True),
            ],
            stop=[SpeechTimeoutUserTurnStopStrategy(user_speech_timeout=0.60)],
        ),
    )

    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=user_params,
        assistant_params=LLMAssistantAggregatorParams(),
    )

    # 4. Agent Reasoning / LLM Service: Hybrid LightAgent or Baseline OpenRouter
    if custom_llm is not None:
        llm_service = custom_llm
    elif getattr(config, "agent_mode", "hybrid") == "hybrid":
        from src.agent import LightAgentVoiceService
        llm_service = LightAgentVoiceService(
            api_key=config.openrouter_api_key,
            base_url=config.openrouter_base_url,
            model=config.openrouter_model,
            system_prompt=config.system_prompt,
            session_id=session_id,
            enable_fast_path=getattr(config, "enable_fast_path", True),
            app_state_getter=app_state_getter,
        )
        logger.info(f"LightAgent Hybrid Voice Service initialized with model='{config.openrouter_model}'")
    else:
        from src.services.openrouter_llm_service import OpenRouterLLMService
        llm_service = OpenRouterLLMService(
            api_key=config.openrouter_api_key,
            base_url=config.openrouter_base_url,
            model=config.openrouter_model,
        )
        logger.info(f"Baseline OpenRouter LLM initialized with model='{config.openrouter_model}'")

    # 5. Text-to-Speech (TTS) Service: Cartesia Sonic (ultra-low latency) or Qwen3-TTS (local)
    if custom_tts is not None:
        tts_service = custom_tts
    elif getattr(config, "tts_engine", "cartesia") == "cartesia" and getattr(config, "cartesia_api_key", None):
        from pipecat.services.cartesia.tts import CartesiaTTSService
        tts_service = CartesiaTTSService(
            api_key=config.cartesia_api_key,
            sample_rate=config.output_sample_rate,
            settings=CartesiaTTSService.Settings(
                voice=config.cartesia_voice,
                model=config.cartesia_model,
            ),
        )
        logger.info(f"Cartesia Sonic TTS initialized with voice='{config.cartesia_voice}', model='{config.cartesia_model}'")
    else:
        tts_service = Qwen3TTSService(
            model_path=config.qwen_model_path,
            voice=config.qwen_voice,
            device=config.qwen_device,
            sample_rate=config.output_sample_rate,
        )
        logger.info(f"Qwen3-TTS configured with voice='{config.qwen_voice}'")

    # 6. Pipeline Assembly
    # Notice: transport.speech_bridge() sits right after stt_service to ensure
    # live interim transcriptions and finalized user utterances are immediately
    # streamed to the UI before user_aggregator consumes them!
    pipeline_elements = [
        transport.input(),
        vad_processor,
        stt_service,
    ]

    if hasattr(transport, "speech_bridge"):
        pipeline_elements.append(transport.speech_bridge())

    pipeline_elements.extend([
        user_aggregator,
        llm_service,
    ])

    if hasattr(transport, "assistant_bridge"):
        pipeline_elements.append(transport.assistant_bridge())

    pipeline_elements.extend([
        tts_service,
        transport.output(),
        assistant_aggregator,
    ])

    pipeline = Pipeline(pipeline_elements)

    # 7. Observers
    observers = []
    if hasattr(transport, "observer"):
        observers.append(transport.observer())

    # 8. Pipeline Worker
    worker = PipelineWorker(
        pipeline,
        observers=observers,
        params=PipelineParams(
            audio_in_sample_rate=config.input_sample_rate,
            audio_out_sample_rate=config.output_sample_rate,
            enable_metrics=True,
            enable_usage_metrics=True,
        ),
    )
    setattr(worker, "_llm_service", llm_service)
    setattr(worker, "_tts_service", tts_service)
    setattr(worker, "_stt_service", stt_service)

    return worker, context
