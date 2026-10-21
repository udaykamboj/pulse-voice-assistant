"""Main entry point for the Real-time Voice Assistant.

Runs a Pipecat voice pipeline connecting:
- Local microphone & speaker transport
- Silero VAD for low-latency turn start/stop detection
- Moonshine neural STT running locally on device
- OpenRouter LLM for intelligent, streaming conversation
- Qwen3-TTS for natural, expressive speech synthesis
"""

import argparse
import asyncio
import sys
from loguru import logger

from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transports.local.audio import LocalAudioTransport, LocalAudioTransportParams

from src.config import load_config, AssistantConfig
from src.pipeline import create_voice_pipeline


async def main_async(config: AssistantConfig):
    """Run the voice assistant with local microphone and speaker."""
    logger.info("Starting Real-time Voice Assistant...")
    logger.info(f"STT Model: Moonshine ({config.moonshine_model})")
    logger.info(f"TTS Model: Qwen3-TTS ({config.qwen_model_path}), Voice: {config.qwen_voice}")
    logger.info(f"LLM: OpenRouter ({config.openrouter_model})")

    # Configure local audio transport (PyAudio input & output)
    transport_params = LocalAudioTransportParams(
        audio_in_enabled=True,
        audio_in_sample_rate=config.input_sample_rate,
        audio_in_channels=config.audio_channels,
        audio_out_enabled=True,
        audio_out_sample_rate=config.output_sample_rate,
        audio_out_channels=config.audio_channels,
    )
    transport = LocalAudioTransport(transport_params)

    # Build the full conversational pipeline
    worker, context = create_voice_pipeline(transport=transport, config=config)

    # Set up runner to handle event loop and graceful shutdown
    runner = PipelineRunner(handle_sigint=True)

    # Greet the user when the pipeline starts
    async def say_greeting():
        # Short delay to allow audio streams to open
        await asyncio.sleep(0.6)
        logger.info("Bot speaking greeting...")
        await worker.queue_frame(
            TTSSpeakFrame(
                text="Hello! I am your AI assistant, powered by Moonshine and Qwen-3 TTS. How can I help you today?"
            )
        )

    asyncio.create_task(say_greeting())

    logger.info("Voice assistant is live! Speak into your microphone (Ctrl+C to quit)...")
    try:
        await runner.run(worker)
    except asyncio.CancelledError:
        logger.info("Assistant session ended.")
    except Exception as e:
        logger.error(f"Error running pipeline: {e}")
        raise


def parse_args() -> AssistantConfig:
    """Parse command line arguments and merge with environment config."""
    config = load_config()

    parser = argparse.ArgumentParser(
        description="Real-time AI Voice Assistant (Pipecat + Moonshine + OpenRouter + Qwen3-TTS)"
    )
    parser.add_argument(
        "--voice",
        type=str,
        default=config.qwen_voice,
        help="Qwen3-TTS voice (e.g. serena, vivian, uncle_fu, ryan, aiden, ono_anna, sohee, eric, dylan)",
    )
    parser.add_argument(
        "--stt-model",
        type=str,
        default=config.moonshine_model,
        help="Moonshine STT model variant (e.g. tiny, base, small-streaming)",
    )
    parser.add_argument(
        "--llm-model",
        type=str,
        default=config.openrouter_model,
        help="OpenRouter LLM model ID (e.g. openai/gpt-4o-mini, google/gemini-2.0-flash-001)",
    )
    parser.add_argument(
        "--device",
        type=str,
        default=config.qwen_device,
        help="Compute device for Qwen3-TTS ('mps', 'cuda', 'cpu')",
    )

    args = parser.parse_args()
    config.qwen_voice = args.voice
    config.moonshine_model = args.stt_model
    config.openrouter_model = args.llm_model
    config.qwen_device = args.device

    return config


def main():
    """Application CLI entry point."""
    config = parse_args()
    try:
        asyncio.run(main_async(config))
    except KeyboardInterrupt:
        logger.info("Voice assistant stopped by user.")
        sys.exit(0)


if __name__ == "__main__":
    main()
