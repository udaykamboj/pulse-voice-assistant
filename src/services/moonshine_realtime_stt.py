"""Real-time streaming Moonshine STT service for Pipecat.

Extends Pipecat's MoonshineSTTService to emit live InterimTranscriptionFrame updates
while the user is actively speaking, providing live speech-to-text feedback in the UI.
"""

import asyncio
import time
from typing import Any
from loguru import logger
import numpy as np

from pipecat.frames.frames import (
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.moonshine.stt import (
    MOONSHINE_SAMPLE_RATE,
    MoonshineSTTService,
)
from pipecat.utils.time import time_now_iso8601


class RealtimeMoonshineSTTService(MoonshineSTTService):
    """Moonshine STT service that produces live interim transcriptions during speech."""

    def __init__(self, *args: Any, interim_interval_secs: float = 0.45, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._interim_interval_secs = interim_interval_secs
        self._last_interim_time = 0.0
        self._interim_task: asyncio.Task | None = None

    async def _handle_vad_user_started_speaking(self, frame: VADUserStartedSpeakingFrame):
        await super()._handle_vad_user_started_speaking(frame)
        self._user_speaking = True
        self._last_interim_time = time.monotonic()

    async def _handle_vad_user_stopped_speaking(self, frame: VADUserStoppedSpeakingFrame):
        if self._interim_task and not self._interim_task.done():
            self._interim_task.cancel()
        await super()._handle_vad_user_stopped_speaking(frame)
        self._user_speaking = False

    async def _handle_user_started_speaking(self, frame: VADUserStartedSpeakingFrame):
        await super()._handle_user_started_speaking(frame)
        self._user_speaking = True
        self._last_interim_time = time.monotonic()

    async def _handle_user_stopped_speaking(self, frame: VADUserStoppedSpeakingFrame):
        if self._interim_task and not self._interim_task.done():
            self._interim_task.cancel()
        await super()._handle_user_stopped_speaking(frame)
        self._user_speaking = False

    async def process_audio_frame(self, frame: InputAudioRawFrame, direction: FrameDirection):
        await super().process_audio_frame(frame, direction)

        now = time.monotonic()
        # Trigger interim transcription if user is speaking and buffer has >= 0.4s audio
        if (
            self._user_speaking
            and len(self._audio_buffer) >= 12800  # 12800 bytes = 0.4s at 16kHz 16-bit mono
            and (now - self._last_interim_time) >= self._interim_interval_secs
            and (self._interim_task is None or self._interim_task.done())
        ):
            self._last_interim_time = now
            audio_snapshot = bytes(self._audio_buffer)
            self._interim_task = asyncio.create_task(self._generate_interim(audio_snapshot))

    async def _generate_interim(self, audio_bytes: bytes):
        """Run non-blocking Moonshine transcription on current speech segment."""
        try:
            audio_float = (np.frombuffer(audio_bytes, dtype=np.int16).astype(np.float32) / 32768.0).tolist()
            transcript = await asyncio.to_thread(
                self._transcriber.transcribe_without_streaming, audio_float, MOONSHINE_SAMPLE_RATE
            )
            text = " ".join(line.text for line in transcript.lines).strip()
            if text and self._user_speaking:
                await self.push_frame(
                    InterimTranscriptionFrame(
                        text=text,
                        user_id=self._user_id,
                        timestamp=time_now_iso8601(),
                    )
                )
        except asyncio.CancelledError:
            pass
        except Exception as e:
            logger.debug(f"Interim Moonshine transcription error: {e}")
