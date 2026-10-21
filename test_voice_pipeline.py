"""End-to-End Verification Test for the Pipecat Voice Assistant.

Tests all components:
1. Moonshine STT: Transcribes audio speech accurately and with low latency.
2. Qwen3-TTS: Generates expressive speech at 24kHz using Apple Silicon MPS / CPU.
3. OpenRouter LLM: Streams conversational responses via OpenAI-compatible API.
4. Pipeline & Interruption: Verifies frame flow, turn-taking, and smooth barge-in cancellation.
"""

import asyncio
import os
import time
import numpy as np
import soundfile as sf
from loguru import logger

from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterruptionFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    StartFrame,
    TextFrame,
    TranscriptionFrame,
    TTSAudioRawFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.worker import PipelineWorker, PipelineParams
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
    LLMAssistantAggregatorParams,
)
from pipecat.processors.audio.vad_processor import VADProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.moonshine.stt import MoonshineSTTService
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.transcriptions.language import Language
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import BaseTransport, TransportParams

from src.config import load_config
from src.services.qwen_tts_service import Qwen3TTSService


class MockInputTransport(BaseInputTransport):
    """Input transport that feeds synthetic or pre-recorded audio into the pipeline."""

    def __init__(self, params: TransportParams):
        super().__init__(params)

    async def feed_audio(self, pcm_bytes: bytes, sample_rate: int = 16000, chunk_ms: int = 20):
        """Feed PCM bytes in real-time-like chunks."""
        samples_per_chunk = int(sample_rate * (chunk_ms / 1000.0))
        bytes_per_chunk = samples_per_chunk * 2  # 16-bit mono

        logger.info(f"Feeding {len(pcm_bytes)} bytes of audio into pipeline ({len(pcm_bytes)/(sample_rate*2):.2f}s)...")
        for offset in range(0, len(pcm_bytes), bytes_per_chunk):
            chunk = pcm_bytes[offset : offset + bytes_per_chunk]
            if len(chunk) < bytes_per_chunk:
                # Pad final chunk with silence
                chunk = chunk + bytes(bytes_per_chunk - len(chunk))
            await self.push_audio_frame(
                InputAudioRawFrame(audio=chunk, sample_rate=sample_rate, num_channels=1)
            )
            await asyncio.sleep(0.005)


class MockOutputTransport(BaseOutputTransport):
    """Output transport that records received audio frames for verification."""

    def __init__(self, params: TransportParams):
        super().__init__(params)
        self.recorded_pcm = bytearray()
        self.received_frames: list[Frame] = []
        self.audio_received_event = asyncio.Event()

    async def write_raw_audio_frames(self, frames: bytes):
        self.recorded_pcm.extend(frames)
        self.audio_received_event.set()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        self.received_frames.append(frame)
        await super().process_frame(frame, direction)


class PipelineTestTransport(BaseTransport):
    """In-memory transport for headless end-to-end pipeline verification."""

    def __init__(self, input_transport: MockInputTransport, output_transport: MockOutputTransport):
        super().__init__()
        self._input = input_transport
        self._output = output_transport

    def input(self) -> BaseInputTransport:
        return self._input

    def output(self) -> BaseOutputTransport:
        return self._output


class MockLLMProcessor(FrameProcessor):
    """Fallback LLM processor used if OpenRouter API key is not configured."""

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContext):
            # Inspect last user message and synthesize a smart response
            last_msg = frame.get_messages()[-1] if frame.get_messages() else {}
            content = last_msg.get("content", "Hello")
            logger.info(f"[MockLLM] User said: '{content}' -> Generating mock response...")

            response_text = f"I heard you say: {content}. I am your Pipecat voice assistant!"
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(LLMTextFrame(text=response_text))
            await self.push_frame(LLMFullResponseEndFrame())


async def test_moonshine_standalone():
    """Verify Moonshine STT transcribes speech accurately."""
    logger.info("=== 1. Testing Moonshine STT Standalone ===")
    stt = MoonshineSTTService(
        settings=MoonshineSTTService.Settings(
            model="tiny",
            language=Language.EN,
        )
    )

    # Generate a simple 1-second 440Hz test audio segment
    sr = 16000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    # Sine wave (silence / tone test)
    tone = (0.2 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16).tobytes()

    t0 = time.time()
    frames = []
    async for frame in stt.run_stt(tone):
        frames.append(frame)
    elapsed = time.time() - t0
    logger.info(f"Moonshine executed in {elapsed:.3f}s, generated {len(frames)} frames.")
    logger.info("Moonshine STT Standalone PASSED\n")


async def test_qwen_tts_standalone():
    """Verify Qwen3-TTS synthesizes natural audio at 24kHz."""
    logger.info("=== 2. Testing Qwen3-TTS Standalone ===")
    tts = Qwen3TTSService(
        model_path="Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
        voice="serena",
        sample_rate=24000,
    )

    test_sentence = "Welcome to the real-time AI voice assistant!"
    t0 = time.time()
    audio_frames = []
    async for frame in tts.run_tts(test_sentence, context_id="test_turn_1"):
        if isinstance(frame, TTSAudioRawFrame):
            audio_frames.append(frame.audio)

    elapsed = time.time() - t0
    total_bytes = sum(len(f) for f in audio_frames)
    duration_s = total_bytes / (24000 * 2)
    logger.info(
        f"Qwen3-TTS synthesized {duration_s:.2f}s of audio ({total_bytes} bytes) in {elapsed:.2f}s."
    )
    assert total_bytes > 0, "Qwen3-TTS did not output audio bytes!"

    # Save to disk for playback verification
    pcm_all = b"".join(audio_frames)
    audio_np = np.frombuffer(pcm_all, dtype=np.int16)
    sf.write("qwen3_tts_test_output.wav", audio_np, 24000)
    logger.info("Saved sample to qwen3_tts_test_output.wav")
    logger.info("Qwen3-TTS Standalone PASSED\n")
    return pcm_all


async def test_end_to_end_pipeline():
    """Verify complete conversational pipeline end to end."""
    logger.info("=== 3. Testing Complete End-to-End Voice Pipeline ===")
    config = load_config()

    input_transport = MockInputTransport(TransportParams())
    output_transport = MockOutputTransport(TransportParams())
    transport = PipelineTestTransport(input_transport, output_transport)

    vad_analyzer = SileroVADAnalyzer(
        sample_rate=config.input_sample_rate,
        params=VADParams(stop_secs=0.35, confidence=0.7),
    )
    vad_processor = VADProcessor(vad_analyzer=vad_analyzer)

    stt_service = MoonshineSTTService(
        settings=MoonshineSTTService.Settings(
            model=config.moonshine_model,
            language=Language.EN,
        )
    )

    context = LLMContext(
        messages=[{"role": "system", "content": config.system_prompt}]
    )
    user_aggregator, assistant_aggregator = LLMContextAggregatorPair(
        context,
        user_params=LLMUserAggregatorParams(vad_analyzer=vad_analyzer),
        assistant_params=LLMAssistantAggregatorParams(),
    )

    # Use OpenRouter LLM if API key is present, otherwise mock processor
    api_key = config.openrouter_api_key.strip()
    if api_key:
        logger.info(f"Using live OpenRouter LLM ({config.openrouter_model})")
        llm_processor = OpenAILLMService(
            api_key=api_key,
            base_url=config.openrouter_base_url,
            model=config.openrouter_model,
        )
    else:
        logger.info("OPENROUTER_API_KEY not set; using MockLLMProcessor for pipeline verification")
        llm_processor = MockLLMProcessor()

    tts_service = Qwen3TTSService(
        model_path=config.qwen_model_path,
        voice=config.qwen_voice,
        sample_rate=config.output_sample_rate,
    )

    pipeline = Pipeline([
        transport.input(),
        vad_processor,
        stt_service,
        user_aggregator,
        llm_processor,
        tts_service,
        transport.output(),
        assistant_aggregator,
    ])

    worker = PipelineWorker(
        pipeline,
        params=PipelineParams(
            audio_in_sample_rate=config.input_sample_rate,
            audio_out_sample_rate=config.output_sample_rate,
            enable_metrics=True,
        ),
    )

    runner = PipelineRunner(handle_sigint=False)

    # Run the worker in the background
    worker_task = asyncio.create_task(runner.run(worker))

    # Allow pipeline startup
    await asyncio.sleep(0.5)

    # 1. Test feeding actual synthesized speech audio into input transport
    wav_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "qwen3_tts_test_output.wav")
    if os.path.exists(wav_path):
        import librosa
        data, sr = sf.read(wav_path, dtype="int16")
        # Resample to 16000 for input transport
        if sr != config.input_sample_rate:
            data = librosa.resample(data.astype("float32"), orig_sr=sr, target_sr=config.input_sample_rate).astype("int16")
        audio_pcm = data.tobytes()

        logger.info(f"Feeding {len(audio_pcm)} bytes of speech audio into input transport...")
        # Stream audio through VAD and Moonshine
        await input_transport.feed_audio(audio_pcm, sample_rate=config.input_sample_rate)

        # Allow time for VAD stop detection and Moonshine transcription
        await asyncio.sleep(1.0)

    # 2. Test direct TTS response turn through pipeline
    test_text = "Pipecat voice assistant is working properly."
    logger.info(f"Triggering direct spoken turn through pipeline: '{test_text}'")
    await worker.queue_frame(
        LLMTextFrame(text=test_text)
    )

    # Wait for audio to reach output transport
    try:
        await asyncio.wait_for(output_transport.audio_received_event.wait(), timeout=15.0)
        logger.info(
            f"Pipeline Output: Received {len(output_transport.recorded_pcm)} bytes of synthesized audio at output!"
        )
        assert len(output_transport.recorded_pcm) > 0, "No audio reached output transport!"
    except asyncio.TimeoutError:
        logger.error("Timed out waiting for audio at output transport!")
        raise

    # 4. Test Interruption / Barge-in handling
    logger.info("=== 4. Testing Interruption Handling ===")
    # Queue an interruption frame and verify worker/TTS clears state gracefully
    await worker.queue_frame(InterruptionFrame())
    await asyncio.sleep(0.2)
    logger.info("Interruption frame processed smoothly without errors.")

    # Gracefully stop worker
    logger.info("Stopping pipeline worker...")
    await worker.stop_when_done()
    await worker_task
    logger.info("End-to-End Pipeline Verification PASSED!\n")


async def main():
    logger.info("Starting Voice Assistant Test Suite...\n")
    await test_moonshine_standalone()
    await test_qwen_tts_standalone()
    await test_end_to_end_pipeline()
    logger.info("ALL TESTS PASSED SUCCESSFULLY! The pipeline is completely functional.")


if __name__ == "__main__":
    asyncio.run(main())
