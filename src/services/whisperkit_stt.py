"""On-device WhisperKit STT with live partials and VAD-finalized transcripts.

The persistent Swift worker owns Core ML models. Audio stays on this Mac; the
browser's PCM stream never goes to a transcription API. One decode runs at a
time and partial snapshots are skipped while busy instead of building a backlog.
"""

import asyncio
import base64
import contextlib
import json
import os
import time
from collections import deque
from pathlib import Path

from loguru import logger
from pipecat.frames.frames import (
    CancelFrame, EndFrame, ErrorFrame, InputAudioRawFrame, InterimTranscriptionFrame,
    StartFrame, TranscriptionFrame, VADUserStartedSpeakingFrame,
    VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.settings import STTSettings
from pipecat.services.stt_service import SegmentedSTTService
from pipecat.transcriptions.language import Language
from pipecat.utils.time import time_now_iso8601

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BINARY = ROOT / "native/WhisperKitSTT/.build/release/whisperkit-stt"


class WhisperKitClient:
    """Serialized JSON-lines connection, shareable across browser sessions."""

    def __init__(self, *, model="openai_whisper-large-v3", binary=None,
                 model_path=None, cache_dir=None, startup_timeout=1200.0,
                 decode_timeout=120.0, warmup=False, compute_units=None):
        self.model = model
        self.binary = Path(binary or DEFAULT_BINARY).expanduser().resolve()
        self.model_path = model_path
        self.cache_dir = str(Path(cache_dir or ROOT / "data/whisperkit").expanduser().resolve())
        self.startup_timeout = startup_timeout
        self.decode_timeout = decode_timeout
        self.warmup = warmup
        self.compute_units = compute_units or os.getenv("WHISPERKIT_COMPUTE_UNITS", "default")
        self._process = None
        self._stderr_task = None
        self._lock = asyncio.Lock()
        self._request_id = 0
        self._shared_requests = set()
        self.is_ready = False

    @property
    def busy(self):
        return self._lock.locked()

    async def _read(self, timeout):
        line = await asyncio.wait_for(self._process.stdout.readline(), timeout)
        if not line:
            raise RuntimeError("WhisperKit worker exited; check server logs")
        result = json.loads(line)
        if result.get("type") == "error":
            raise RuntimeError(result.get("error", "WhisperKit failed"))
        return result

    async def _drain_stderr(self, process):
        while line := await process.stderr.readline():
            logger.debug("WhisperKit: {}", line.decode(errors="replace").rstrip()[:1500])

    async def _start_locked(self):
        if self.is_ready and self._process and self._process.returncode is None:
            return
        await self.close()
        if not self.binary.is_file():
            raise RuntimeError(
                "WhisperKit worker is missing. Run: swift build -c release "
                "--package-path native/WhisperKitSTT"
            )
        env = dict(os.environ, WHISPERKIT_MODEL=self.model,
                   WHISPERKIT_CACHE_DIR=self.cache_dir,
                   WHISPERKIT_COMPUTE_UNITS=self.compute_units,
                   WHISPERKIT_WARMUP="1" if self.warmup else "0")
        if self.model_path:
            env["WHISPERKIT_MODEL_PATH"] = str(Path(self.model_path).expanduser().resolve())
        logger.info("Loading WhisperKit {} (first run downloads and specializes Core ML models)", self.model)
        self._process = await asyncio.create_subprocess_exec(
            str(self.binary), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            env=env, cwd=ROOT, limit=8 * 1024 * 1024,
        )
        self._stderr_task = asyncio.create_task(self._drain_stderr(self._process))
        try:
            response = await self._read(self.startup_timeout)
            if response.get("type") != "ready":
                raise RuntimeError("Invalid WhisperKit startup response")
            self.is_ready = True
            logger.info("WhisperKit {} ready for live transcription", self.model)
        except BaseException:
            await self.close()
            raise

    async def start(self):
        async with self._lock:
            await self._start_locked()

    async def transcribe(self, audio: bytes, *, language="en", final=False, on_partial=None):
        async with self._lock:
            return await self._transcribe_locked(audio, language=language, final=final, on_partial=on_partial)

    async def transcribe_shared(self, audio: bytes, **kwargs):
        # Waiting work is cancellable. Only a request already written to the
        # worker must drain, so disconnected sessions cannot leave a queue of
        # obsolete microphone segments ahead of a live person's speech.
        await self._lock.acquire()
        task = asyncio.create_task(self._transcribe_locked(audio, **kwargs))
        self._shared_requests.add(task)
        def finished(done):
            self._shared_requests.discard(done)
            self._lock.release()
            if not done.cancelled():
                done.exception()
        task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def _transcribe_locked(self, audio, *, language="en", final=False, on_partial=None):
        await self._start_locked()
        self._request_id += 1
        request = dict(id=self._request_id, audio=base64.b64encode(audio).decode("ascii"),
                       language=language or None, final=final)
        try:
            self._process.stdin.write((json.dumps(request) + "\n").encode())
            await self._process.stdin.drain()
            deadline = time.monotonic() + self.decode_timeout
            while True:
                result = await self._read(max(0.001, deadline - time.monotonic()))
                if result.get("id") != self._request_id:
                    raise RuntimeError("WhisperKit response does not match request")
                if result.get("type") == "partial":
                    if on_partial:
                        await on_partial(result)
                elif result.get("type") == "transcription":
                    return result
                else:
                    raise RuntimeError("Invalid WhisperKit response type")
        except BaseException:
            await self.close()
            raise

    async def close(self):
        self.is_ready = False
        process, self._process = self._process, None
        if process and process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except asyncio.TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if self._stderr_task:
            self._stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stderr_task
            self._stderr_task = None


class WhisperKitSTTService(SegmentedSTTService):
    """Continuously sample speech for live text; only final text enters LLM context."""

    def __init__(self, *, client=None, model="openai_whisper-large-v3", language="en",
                 binary=None, model_path=None, cache_dir=None, interim_interval_secs=0.25,
                 preview_client=None, preview_model=None,
                 final_timeout_secs=None,
                 **kwargs):
        self._language = language or None
        super().__init__(sample_rate=16000, settings=STTSettings(model=model, language=None), **kwargs)
        self._client = client or WhisperKitClient(
            model=model, binary=binary, model_path=model_path, cache_dir=cache_dir)
        self._owns_client = client is None
        self._preview_client = preview_client or (
            WhisperKitClient(model=preview_model, binary=binary, cache_dir=cache_dir, warmup=True)
            if preview_model else self._client)
        self._owns_preview_client = preview_client is None and self._preview_client is not self._client
        self._interval = max(0.1, interim_interval_secs)
        self._interim_task = None
        self._epoch = 0
        self._last_interim_time = 0.0
        self._last_text = ""
        self._live_words = []
        self._finalizing = False
        self._utterances = deque()
        self._shared_decodes = set()
        self._final_timeout = float(final_timeout_secs or os.getenv("WHISPERKIT_FINAL_TIMEOUT_SECONDS", "20"))

    @property
    def wants_wav_segments(self):
        return False

    async def start(self, frame: StartFrame):
        await super().start(frame)
        try:
            # Borrowed workers belong to the server. A recovering microphone
            # worker must never hold StartFrame and block unrelated typed turns.
            clients = set()
            if self._owns_client:
                clients.add(self._client)
            if self._owns_preview_client:
                clients.add(self._preview_client)
            await asyncio.gather(*(client.start() for client in clients))
        except Exception as exc:
            await self.push_error(f"WhisperKit startup failed: {exc}", exception=exc, fatal=True)

    async def _handle_user_started_speaking(self, frame: VADUserStartedSpeakingFrame):
        self._epoch += 1
        self._last_text = ""
        self._live_words = []
        self._last_interim_time = time.monotonic() - self._interval
        await super()._handle_user_started_speaking(frame)

    async def _handle_vad_user_started_speaking(self, frame: VADUserStartedSpeakingFrame):
        frame.metadata["utterance_id"] = self._epoch + 1
        await super()._handle_vad_user_started_speaking(frame)

    async def _handle_user_stopped_speaking(self, frame: VADUserStoppedSpeakingFrame):
        self._utterances.append(self._epoch)
        self._epoch += 1  # In-flight partials must not overwrite a finalized turn.
        await super()._handle_user_stopped_speaking(frame)

    async def process_audio_frame(self, frame: InputAudioRawFrame, direction: FrameDirection):
        await super().process_audio_frame(frame, direction)
        now = time.monotonic()
        preview_available = (self._preview_client is not self._client
                             or (not self._finalizing and self._segment_queue.empty()))
        if (self._user_speaking and len(self._audio_buffer) >= 8000
                and now - self._last_interim_time >= self._interval
                and not self._preview_client.busy and preview_available
                and (self._interim_task is None or self._interim_task.done())):
            self._last_interim_time = now
            # Bound each live decode to 25 seconds. Preserve older words using
            # timestamps; the final pass re-decodes the complete utterance.
            offset = max(0, len(self._audio_buffer) - 25 * 32000)
            audio = bytes(self._audio_buffer[offset:])
            self._interim_task = asyncio.create_task(
                self._generate_interim(audio, self._epoch, offset / 32000))

    async def _generate_interim(self, audio, epoch, offset):
        try:
            previous = [w for w in self._live_words if w["end"] <= offset]

            async def emit_partial(result):
                if epoch != self._epoch or not self._user_speaking:
                    return
                text = (("".join(w["word"] for w in previous) + " " + result["text"]).strip()
                        if previous else result["text"].strip())
                if text and text != self._last_text:
                    self._last_text = text
                    await self.push_frame(InterimTranscriptionFrame(
                        text=text, user_id=self._user_id, timestamp=time_now_iso8601(),
                        result=dict(result, utterance_id=epoch)))

            result = await self._transcribe(self._preview_client,
                audio, language=self._language, on_partial=emit_partial)
            if epoch != self._epoch or not self._user_speaking:
                return
            words = [dict(w, start=w["start"] + offset, end=w["end"] + offset)
                     for w in result.get("words", [])]
            self._live_words = previous + words
            text = (("".join(w["word"] for w in previous) + " " + result["text"]).strip()
                    if previous else result["text"].strip())
            if text and text != self._last_text:
                self._last_text = text
                result = dict(result, words=self._live_words, utterance_id=epoch)
                await self.push_frame(InterimTranscriptionFrame(
                    text=text, user_id=self._user_id, timestamp=time_now_iso8601(), result=result))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            await self.push_error(f"WhisperKit live transcription failed: {exc}", exception=exc)

    async def run_stt(self, audio: bytes):
        self._finalizing = True
        utterance_id = self._utterances.popleft() if self._utterances else self._epoch
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(self._transcribe(self._client, audio,
                language=self._language, final=True), self._final_timeout)
            logger.info("WhisperKit final completed in {:.3f}s; stage timings: {}",
                        time.monotonic() - started, result.get("timings", {}))
            result = dict(result, utterance_id=utterance_id)
            text = result["text"].strip()
            try:
                language = Language(result.get("language", ""))
            except ValueError:
                language = None
            # Empty finals also clear any speculative partial bubble in the UI.
            yield TranscriptionFrame(text=text, user_id=self._user_id,
                                     timestamp=time_now_iso8601(), language=language,
                                     result=result, finalized=True)
        except Exception as exc:
            # Empty final releases the speculative text/turn without sending
            # uncertain preview words to the model as a confirmed utterance.
            yield TranscriptionFrame(text="", user_id=self._user_id,
                timestamp=time_now_iso8601(), result={"utterance_id": utterance_id}, finalized=True)
            timeout = isinstance(exc, asyncio.TimeoutError)
            notice = ErrorFrame(error=("Speech recognition took too long. Please try a shorter phrase or type your message."
                if timeout else "Speech recognition failed. Please try again or type your message."))
            notice.metadata["code"] = "stt_timeout" if timeout else "stt_failed"
            yield notice
        finally:
            self._finalizing = False

    async def _transcribe(self, client, audio, **kwargs):
        owned = ((client is self._client and self._owns_client)
                 or (client is self._preview_client and self._owns_preview_client))
        if owned:
            return await client.transcribe(audio, **kwargs)
        if hasattr(client, "transcribe_shared"):
            return await client.transcribe_shared(audio, **kwargs)
        # Cancelling a session must not cancel the shared JSON reader: doing so
        # terminates the resident Core ML worker to avoid stale protocol replies.
        # Let the request drain in the background; epoch checks suppress output
        # from the disconnected utterance. The client's decode timeout bounds it.
        task = asyncio.create_task(client.transcribe(audio, **kwargs))
        self._shared_decodes.add(task)
        def finished(done):
            self._shared_decodes.discard(done)
            if not done.cancelled():
                done.exception()  # Detached failures are consumed, never leaked.
        task.add_done_callback(finished)
        return await asyncio.shield(task)

    async def _stop_interim(self):
        self._epoch += 1
        if self._interim_task:
            self._interim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._interim_task
            self._interim_task = None

    async def stop(self, frame: EndFrame):
        await self._stop_interim()
        if self._user_speaking and self._audio_buffer:
            await self._handle_user_stopped_speaking(VADUserStoppedSpeakingFrame())
        await super().stop(frame)
        if self._owns_client:
            await self._client.close()
        if self._owns_preview_client:
            await self._preview_client.close()

    async def cancel(self, frame: CancelFrame):
        self._epoch += 1
        if self._interim_task:
            self._interim_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._interim_task
            self._interim_task = None
        await super().cancel(frame)
        if self._owns_client:
            await self._client.close()
        if self._owns_preview_client:
            await self._preview_client.close()

    async def cleanup(self):
        await self._stop_interim()
        await self._cancel_segment_task()
        if self._owns_client:
            await self._client.close()
        if self._owns_preview_client:
            await self._preview_client.close()
        await super().cleanup()
