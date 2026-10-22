"""Custom Pipecat transport connecting WebSocket browser clients to the voice pipeline.

Provides:
- BrowserInputTransport: Ingests 16kHz PCM audio bytes and typed user messages.
- BrowserSpeechBridge: Intercepts VAD and STT transcription frames immediately after WhisperKit,
  streaming live interim words and finalized speech to the UI in real time.
- BrowserOutputTransport: Streams synthesized 24kHz PCM audio frames and events to the browser.
- BrowserPipelineObserver: Global pipeline observer capturing streaming LLM tokens, status, and interruptions.
"""

import asyncio
import json
from loguru import logger
from fastapi import WebSocket

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    CancelFrame,
    EndFrame,
    ErrorFrame,
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    InterruptionFrame,
    LLMMessagesAppendFrame,
    LLMFullResponseStartFrame,
    LLMFullResponseEndFrame,
    LLMTextFrame,
    LLMThoughtEndFrame,
    LLMThoughtStartFrame,
    LLMThoughtTextFrame,
    OutputAudioRawFrame,
    StartFrame,
    TextFrame,
    TranscriptionFrame,
    TTSStartedFrame,
    TTSStoppedFrame,
    TTSTextFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.observers.base_observer import BaseObserver, FramePushed
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from src.services.english_only import non_english_script


class BrowserSpeechBridge(FrameProcessor):
    """Placed directly after WhisperKit STT in the pipeline to stream live transcriptions to the UI.

    Because LLMUserAggregator consumes InterimTranscriptionFrame and TranscriptionFrame without
    pushing them downstream, this bridge intercepts them before aggregation and sends them over WebSocket.
    """

    def __init__(self, websocket: WebSocket, send_lock: asyncio.Lock, **kwargs):
        super().__init__(**kwargs)
        self._websocket = websocket
        self._send_lock = send_lock
        self._bot_speaking = False

    def set_bot_speaking(self, speaking: bool):
        self._bot_speaking = speaking

    async def _safe_send_json(self, payload: dict):
        try:
            async with self._send_lock:
                await self._websocket.send_text(json.dumps(payload))
        except Exception as e:
            logger.debug(f"SpeechBridge WebSocket send failed: {e}")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, InterimTranscriptionFrame):
            # Real-time interim words from WhisperKit while user is speaking
            logger.debug("SpeechBridge: Live interim transcription received")
            await self._safe_send_json({
                "type": "interim_transcription",
                "text": frame.text,
                "role": "user",
                "words": (frame.result or {}).get("words", []),
                "utterance_id": (frame.result or {}).get("utterance_id"),
            })

        elif isinstance(frame, TranscriptionFrame):
            # Finalized transcription of user utterance from WhisperKit STT
            if getattr(frame, "user_id", None) != "manual":
                logger.info("SpeechBridge: Finalized user transcription received")
                await self._safe_send_json({
                    "type": "user_transcription",
                    "text": frame.text,
                    "role": "user",
                    "is_final": True,
                    "words": (frame.result or {}).get("words", []),
                    "utterance_id": (frame.result or {}).get("utterance_id"),
                })

        elif isinstance(frame, VADUserStartedSpeakingFrame):
            logger.info("SpeechBridge: Microphone speech detected by VAD")
            await self._safe_send_json({
                "type": "user_started_speaking",
                "state": "listening",
                "user_speaking": True,
                "utterance_id": frame.metadata.get("utterance_id"),
            })

        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            logger.info("SpeechBridge: Microphone speech ended by VAD")
            await self._safe_send_json({
                "type": "user_stopped_speaking",
                "user_speaking": False,
            })

        # CRITICAL: Always forward frame downstream so LLMUserAggregator receives it!
        await self.push_frame(frame, direction)


class AssistantTextBridge(FrameProcessor):
    """Bridge placed directly between LLMService and TTSService to stream raw punctuated assistant text to the UI."""

    def __init__(self, websocket: WebSocket, send_lock: asyncio.Lock, **kwargs):
        super().__init__(**kwargs)
        self._websocket = websocket
        self._send_lock = send_lock
        self._language_rejected = False

    async def _safe_send_json(self, payload: dict):
        try:
            async with self._send_lock:
                await self._websocket.send_text(json.dumps(payload))
        except Exception as e:
            logger.debug(f"AssistantTextBridge WebSocket send failed: {e}")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, LLMFullResponseStartFrame):
            self._language_rejected = False
            await self._safe_send_json({"type": "response_start"})
        elif isinstance(frame, LLMFullResponseEndFrame):
            await self._safe_send_json({"type": "response_end", "failed": bool(frame.metadata.get("failed"))})
        elif isinstance(frame, (LLMTextFrame, TextFrame)) and not isinstance(frame, (TTSTextFrame, InterimTranscriptionFrame, TranscriptionFrame)):
            if hasattr(frame, "text") and frame.text:
                if self._language_rejected:
                    return
                if non_english_script(frame.text):
                    self._language_rejected = True
                    await self._safe_send_json({"type": "error", "code": "response_language",
                        "error": "The model returned a reply in the wrong language. Please try again in English."})
                    return
                await self._safe_send_json({
                    "type": "bot_text_chunk",
                    "text": frame.text,
                    "role": "assistant",
                })

        await self.push_frame(frame, direction)


class BrowserPipelineObserver(BaseObserver):
    """Global pipeline observer ensuring status and interruptions reach the UI."""

    def __init__(self, websocket: WebSocket, send_lock: asyncio.Lock, speech_bridge: BrowserSpeechBridge):
        super().__init__(observe_every_push=False)
        self._websocket = websocket
        self._send_lock = send_lock
        self._speech_bridge = speech_bridge

    async def _safe_send_json(self, payload: dict):
        try:
            async with self._send_lock:
                await self._websocket.send_text(json.dumps(payload))
        except Exception as e:
            logger.debug(f"Observer WebSocket send failed: {e}")

    async def on_push_frame(self, data: FramePushed):
        frame = data.frame
        if isinstance(frame, (BotStartedSpeakingFrame, TTSStartedFrame)):
            self._speech_bridge.set_bot_speaking(True)
            await self._safe_send_json({
                "type": "status",
                "state": "speaking",
                "speaking": True,
            })

        elif isinstance(frame, (BotStoppedSpeakingFrame, TTSStoppedFrame)):
            self._speech_bridge.set_bot_speaking(False)
            await self._safe_send_json({
                "type": "status",
                "state": "idle",
                "speaking": False,
            })

        elif isinstance(frame, InterruptionFrame):
            self._speech_bridge.set_bot_speaking(False)
            await self._safe_send_json({
                "type": "interrupted",
            })

        elif isinstance(frame, ErrorFrame):
            logger.warning(f"Pipeline reported error: {frame.error}")
            await self._safe_send_json({
                "type": "error",
                "error": str(frame.error),
                "code": frame.metadata.get("code", "pipeline_error"),
            })


class BrowserInputTransport(FrameProcessor):
    """Input transport that ingests audio PCM bytes and commands from a browser WebSocket."""

    def __init__(self, sample_rate: int = 16000, **kwargs):
        super().__init__(**kwargs)
        self._sample_rate = sample_rate
        self._is_muted = True

    def set_muted(self, muted: bool):
        """Update hardware microphone mute status."""
        self._is_muted = muted
        logger.info(f"BrowserInputTransport mute set to {muted}")

    async def push_browser_audio(self, pcm_bytes: bytes):
        """Push raw 16kHz PCM audio received from browser microphone."""
        if self._is_muted:
            return

        await self.push_frame(
            InputAudioRawFrame(
                audio=pcm_bytes,
                sample_rate=self._sample_rate,
                num_channels=1,
            )
        )

    async def push_user_text(self, text: str):
        """Push a direct text message from user manual typing."""
        logger.info("Pushing a direct user turn to the agent")
        await self.push_frame(
            LLMMessagesAppendFrame(
                messages=[{"role": "user", "content": text}],
                run_llm=True,
            )
        )

    async def trigger_interruption(self):
        """Immediately trigger an interruption frame to stop ongoing speech."""
        logger.info("Triggering user interruption in pipeline...")
        await self.broadcast_frame(InterruptionFrame)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        await self.push_frame(frame, direction)


from src.services.qwen_tts_service import TTSWordTimestampsFrame


class BrowserOutputTransport(FrameProcessor):
    """Output transport that streams synthesized 24kHz audio and karaoke timestamps to the browser WebSocket."""

    def __init__(self, websocket: WebSocket, send_lock: asyncio.Lock, **kwargs):
        super().__init__(**kwargs)
        self._websocket = websocket
        self._send_lock = send_lock
        self._turn_baseline_pts = None

    async def _safe_send_json(self, payload: dict):
        """Send JSON message to the client safely."""
        try:
            async with self._send_lock:
                await self._websocket.send_text(json.dumps(payload))
        except Exception as e:
            logger.debug(f"Failed to send JSON to browser: {e}")

    async def _safe_send_bytes(self, data: bytes):
        """Send binary audio bytes to the client safely."""
        try:
            async with self._send_lock:
                await self._websocket.send_bytes(data)
        except Exception as e:
            logger.debug(f"Failed to send binary to browser: {e}")

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)

        if isinstance(frame, TTSWordTimestampsFrame):
            # Real-time word-level karaoke timestamps matching incoming audio (Qwen3-TTS)
            await self._safe_send_json({
                "type": "tts_words",
                "chunk_id": frame.chunk_id,
                "text": frame.text,
                "duration": frame.duration,
                "words": frame.words,
            })

        elif isinstance(frame, TTSStartedFrame):
            self._turn_baseline_pts = None
            await self._safe_send_json({
                "type": "tts_started",
            })

        elif isinstance(frame, TTSStoppedFrame):
            self._turn_baseline_pts = None
            await self._safe_send_json({
                "type": "tts_stopped",
            })

        elif isinstance(frame, TTSTextFrame):
            # Native word timestamp emitted by Cartesia Sonic
            # In Pipecat, frame.pts is absolute nanoseconds (monotonic baseline + word offset).
            # Convert to relative seconds from speech start so browser Web Audio
            # timeline highlights words accurately alongside audio playback!
            pts_val = getattr(frame, "pts", None)
            if pts_val is not None:
                if self._turn_baseline_pts is None:
                    self._turn_baseline_pts = pts_val
                offset_sec = max(0.0, (pts_val - self._turn_baseline_pts) / 1e9)
            else:
                offset_sec = None

            await self._safe_send_json({
                "type": "tts_word",
                "word": frame.text,
                "pts": round(offset_sec, 3) if offset_sec is not None else None,
            })

        elif isinstance(frame, OutputAudioRawFrame):
            # Binary 24kHz PCM audio from Cartesia / Qwen3-TTS
            if frame.audio:
                await self._safe_send_bytes(frame.audio)

        # Always push frame downstream so LLMAssistantAggregator and Pipeline::Sink receive StartFrame!
        await self.push_frame(frame, direction)


class BrowserTransport:
    """Composite Pipecat transport bridging browser WebSockets to the voice pipeline."""

    def __init__(self, websocket: WebSocket, sample_rate_out: int = 24000):
        self._send_lock = asyncio.Lock()
        self._input = BrowserInputTransport(sample_rate=16000)
        self._bridge = BrowserSpeechBridge(websocket, self._send_lock)
        self._assistant_bridge = AssistantTextBridge(websocket, self._send_lock)
        self._output = BrowserOutputTransport(websocket, self._send_lock)
        self._observer = BrowserPipelineObserver(websocket, self._send_lock, self._bridge)

    def input(self) -> BrowserInputTransport:
        return self._input

    def speech_bridge(self) -> BrowserSpeechBridge:
        return self._bridge

    def assistant_bridge(self) -> AssistantTextBridge:
        return self._assistant_bridge

    def output(self) -> BrowserOutputTransport:
        return self._output

    def observer(self) -> BrowserPipelineObserver:
        return self._observer
