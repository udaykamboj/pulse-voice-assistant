"""Pipeline assembly for the real-time AI voice assistant.

Connects:
- Audio Input (Microphone / WebSocket)
- Silero VAD (Sensitive voice activity detection & conversational turn-taking)
- WhisperKit large-v3 STT (Core ML on-device recognition with live interim frames)
- Speech Bridge (Immediate live streaming of words and user events to the UI)
- Context Aggregators (User/Assistant turn & context tracking)
- OpenRouter LLM (Streaming completions with MiniMax M3.1 Flash / GPT-4o-mini)
- Qwen3-TTS (Local expressive neural text-to-speech)
- Audio Output (24kHz Web Audio playback)
"""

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
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.transports.base_transport import BaseTransport

from src.config import AssistantConfig
from src.services.qwen_tts_service import Qwen3TTSService, Qwen3TTSSettings
from src.services.whisperkit_stt import WhisperKitSTTService, WhisperKitClient


def create_voice_pipeline(
    transport: BaseTransport,
    config: AssistantConfig,
    custom_tts: Qwen3TTSService | None = None,
    custom_llm: Any | None = None,
    session_id: str = "default_session",
    app_state_getter: Any | None = None,
    voice_updater: Any | None = None,
    stt_client: WhisperKitClient | None = None,
    stt_preview_client: WhisperKitClient | None = None,
) -> tuple[PipelineWorker, LLMContext]:
    """Build and wire the end-to-end voice assistant pipeline.

    Args:
        transport: Input/output audio transport (BrowserTransport, etc.).
        config: Assistant configuration parameters.
        custom_tts: Optional pre-initialized Qwen3TTSService.
        custom_llm: Optional pre-initialized LLM / Agent service.
        session_id: Active session identifier for context and persistence.
        app_state_getter: Optional callback returning live application state for tools.
        voice_updater: Optional callback to dynamically switch TTS voice timbre.
        stt_client: Optional shared WhisperKit worker with resident Core ML models.

    Returns:
        Tuple of (PipelineWorker, LLMContext).
    """
    logger.info(f"Assembling voice assistant pipeline (mode='{getattr(config, 'agent_mode', 'hybrid')}', session='{session_id}')...")

    # 1. Voice Activity Detection (VAD)
    # Detect speech early for live previews. Recognized words still control barge-in.
    vad_analyzer = SileroVADAnalyzer(
        sample_rate=config.input_sample_rate,
        params=VADParams(
            confidence=0.7,
            start_secs=0.12,
            stop_secs=0.75,
            min_volume=0.4,
        ),
    )
    vad_processor = VADProcessor(vad_analyzer=vad_analyzer)

    # 2. Live WhisperKit STT. Partials reach the UI before turn aggregation.
    stt_service = WhisperKitSTTService(
        client=stt_client,
        preview_client=stt_preview_client,
        preview_model=config.whisperkit_preview_model,
        model=config.whisperkit_model,
        language=config.whisperkit_language,
        binary=config.whisperkit_binary,
        model_path=config.whisperkit_model_path,
        cache_dir=config.whisperkit_cache_dir,
        interim_interval_secs=config.whisperkit_interim_interval,
    )
    logger.info("WhisperKit live STT configured: {}", config.whisperkit_model)

    # 3. Conversation Context & Aggregators
    initial_messages = [
        {"role": "system", "content": config.system_prompt}
    ]
    context = LLMContext(messages=initial_messages)

    user_params = LLMUserAggregatorParams(
        user_turn_stop_timeout=130.0,  # Wait for large-v3 finals instead of the 5s fallback.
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
    elif getattr(config, "agent_mode", "pulse") in {"pulse", "hybrid"}:
        from dataclasses import replace
        from src.agent.pulse_service import PulseVoiceService
        from pulse_agent.runtime.settings import Settings
        pulse_settings = replace(Settings.from_env(), api_key=config.openrouter_api_key,
            model=config.openrouter_model, base_url=config.openrouter_base_url,
            timeout=min(10, Settings.from_env().timeout))
        llm_service = PulseVoiceService(settings=pulse_settings)
        logger.info("Pulse LightAgent voice service initialized with Core and crash knowledge")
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
        from pipecat.services.tts_service import TextAggregationMode
        tts_service = CartesiaTTSService(
            api_key=config.cartesia_api_key,
            sample_rate=config.output_sample_rate,
            # Pulse already releases filtered, complete sentences. Forward each
            # directly; do not wait for another sentence or a server buffer.
            text_aggregation_mode=(TextAggregationMode.TOKEN if getattr(llm_service,
                "emits_filtered_sentences", False) else TextAggregationMode.SENTENCE),
            max_buffer_delay_ms=0,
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
