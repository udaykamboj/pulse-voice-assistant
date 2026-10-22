"""Streaming lifecycle and subprocess protocol regression tests (no model download)."""

import asyncio
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from pipecat.frames.frames import (
    Frame, InputAudioRawFrame, InterimTranscriptionFrame, TranscriptionFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from src.services.whisperkit_stt import WhisperKitClient, WhisperKitSTTService


class FakeClient:
    busy = False

    def __init__(self):
        self.calls = []
        self.release = asyncio.Event()
        self.release.set()

    async def transcribe(self, audio, *, language, final=False, on_partial=None):
        self.calls.append((audio, final))
        self.busy = True
        try:
            await self.release.wait()
            return {"text": "Hello world." if final else "Hello", "language": "en",
                    "words": [{"word": " Hello", "start": 0.0, "end": 0.4}]}
        finally:
            self.busy = False

    async def start(self):
        pass

    async def close(self):
        pass


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    def service(self, client=None):
        stt = WhisperKitSTTService(client=client or FakeClient(), interim_interval_secs=0.1)
        stt._settings.validate_complete()
        stt._audio_buffer_size_1s = 32000
        stt.push_frame = AsyncMock()
        stt.emit_stt_usage_metrics = AsyncMock()
        return stt

    async def feed(self, stt, audio=b"\x01\x00" * 16000):
        stt._last_interim_time = time.monotonic() - 1
        await stt.process_audio_frame(
            InputAudioRawFrame(audio, 16000, 1), FrameDirection.DOWNSTREAM)
        await asyncio.sleep(0)

    async def test_live_before_pause_and_final_after_pause(self):
        stt = self.service()
        await stt._handle_user_started_speaking(VADUserStartedSpeakingFrame())
        await self.feed(stt)
        await stt._interim_task
        partial = stt.push_frame.call_args.args[0]
        self.assertIsInstance(partial, InterimTranscriptionFrame)
        self.assertTrue(stt._user_speaking)
        self.assertEqual(partial.text, "Hello")
        await stt._handle_user_stopped_speaking(VADUserStoppedSpeakingFrame())
        frames = [f async for f in stt.run_stt(await stt._segment_queue.get())]
        self.assertEqual(len(frames), 1)
        self.assertIsInstance(frames[0], TranscriptionFrame)
        self.assertEqual(frames[0].text, "Hello world.")
        self.assertTrue(frames[0].finalized)
        self.assertEqual(frames[0].result["utterance_id"], partial.result["utterance_id"])
        self.assertEqual(frames[0].result["words"][0]["end"], 0.4)

    async def test_late_partial_is_discarded_and_no_decode_backlog(self):
        client = FakeClient()
        client.release.clear()
        stt = self.service(client)
        await stt._handle_user_started_speaking(VADUserStartedSpeakingFrame())
        await self.feed(stt)
        for _ in range(5):
            await self.feed(stt)
        self.assertEqual(len(client.calls), 1)
        await stt._handle_user_stopped_speaking(VADUserStoppedSpeakingFrame())
        await stt._handle_user_started_speaking(VADUserStartedSpeakingFrame())
        client.release.set()
        await stt._interim_task
        stt.push_frame.assert_not_called()

    async def test_long_speech_keeps_live_window_bounded_and_final_complete(self):
        stt = self.service()
        await stt._handle_user_started_speaking(VADUserStartedSpeakingFrame())
        await self.feed(stt, b"\x01\x00" * (16000 * 35))
        await stt._interim_task
        self.assertEqual(len(stt._client.calls[0][0]), 25 * 32000)
        self.assertEqual(stt.push_frame.call_args.args[0].result["words"][0]["start"], 10)
        await stt._handle_user_stopped_speaking(VADUserStoppedSpeakingFrame())
        final = await stt._segment_queue.get()
        self.assertGreaterEqual(len(final), 35 * 32000)

    async def test_empty_final_clears_speculative_text(self):
        stt = self.service()
        stt._client.transcribe = AsyncMock(return_value={"text": "", "words": []})
        frames = [f async for f in stt.run_stt(b"\0" * 32000)]
        self.assertEqual(frames[0].text, "")
        self.assertTrue(frames[0].finalized)

    async def test_slow_final_is_bounded_and_does_not_promote_preview_to_final(self):
        client = FakeClient()
        client.release.clear()
        stt = self.service(client)
        stt._final_timeout = .02
        stt._last_text = "Unconfirmed preview"
        try:
            frames = [f async for f in stt.run_stt(b"\0" * 32000)]
            self.assertEqual(frames[0].text, "")
            self.assertTrue(frames[0].finalized)
            self.assertEqual(frames[1].metadata["code"], "stt_timeout")
            self.assertNotIn("Unconfirmed", str(frames))
        finally:
            client.release.set()
            await asyncio.gather(*stt._shared_decodes)

    async def test_preview_continues_while_previous_large_v3_final_is_busy(self):
        final_client = FakeClient()
        final_client.busy = True
        preview_client = FakeClient()
        stt = WhisperKitSTTService(client=final_client, preview_client=preview_client)
        stt._audio_buffer_size_1s = 32000
        stt.push_frame = AsyncMock()
        stt._finalizing = True
        await stt._handle_user_started_speaking(VADUserStartedSpeakingFrame())
        await self.feed(stt)
        await stt._interim_task
        self.assertEqual(len(preview_client.calls), 1)
        self.assertEqual(len(final_client.calls), 0)
        self.assertEqual(stt.push_frame.call_args.args[0].text, "Hello")


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        binary = Path(self.temp.name) / "worker"
        binary.write_text("#!/usr/bin/env python3\n" + '''import base64,json,sys,time
print(json.dumps({"type":"ready"}),flush=True)
for line in sys.stdin:
    r=json.loads(line)
    audio=base64.b64decode(r["audio"])
    if audio == b"wait": time.sleep(10)
    if audio == b"stream":
        print(json.dumps({"type":"partial","id":r["id"],"text":"draft"}),flush=True)
        time.sleep(0.1)
    print(json.dumps({"type":"transcription","id":r["id"],
                      "text":audio.decode(),"words":[],"is_final":r["final"]}),flush=True)
''')
        binary.chmod(0o755)
        self.client = WhisperKitClient(binary=binary, decode_timeout=0.2)

    async def asyncTearDown(self):
        await self.client.close()
        self.temp.cleanup()

    async def test_serialized_concurrent_requests_keep_responses_matched(self):
        replies = await asyncio.gather(*(self.client.transcribe(str(i).encode()) for i in range(5)))
        self.assertEqual([r["text"] for r in replies], list("01234"))

    async def test_decoder_tokens_are_delivered_before_inference_finishes(self):
        arrived = asyncio.Event()
        partials = []
        async def on_partial(result):
            partials.append(result["text"])
            arrived.set()
        task = asyncio.create_task(self.client.transcribe(b"stream", on_partial=on_partial))
        await asyncio.wait_for(arrived.wait(), 2)
        self.assertFalse(task.done())
        self.assertEqual(partials, ["draft"])
        self.assertEqual((await task)["text"], "stream")

    async def test_cancelled_session_drains_shared_decoder_without_restarting_worker(self):
        stt = WhisperKitSTTService(client=self.client)
        arrived = asyncio.Event()
        async def partial(result):
            arrived.set()
        request = asyncio.create_task(stt._transcribe(self.client, b"stream", on_partial=partial))
        await asyncio.wait_for(arrived.wait(), 2)
        pid = self.client._process.pid
        request.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await request
        next_result = await self.client.transcribe(b"next")
        self.assertEqual(next_result["text"], "next")
        self.assertEqual(self.client._process.pid, pid)
        self.assertTrue(self.client.is_ready)

    async def test_cancelled_queued_session_never_reaches_shared_decoder(self):
        partial_seen = asyncio.Event()
        async def partial(result):
            partial_seen.set()
        active = asyncio.create_task(self.client.transcribe_shared(b"stream", on_partial=partial))
        await asyncio.wait_for(partial_seen.wait(), 2)
        queued = asyncio.create_task(self.client.transcribe_shared(b"abandoned"))
        await asyncio.sleep(0)
        queued.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await queued
        await active
        self.assertEqual(self.client._request_id, 1)
        self.assertEqual((await self.client.transcribe_shared(b"live"))["text"], "live")
        self.assertEqual(self.client._request_id, 2)

    async def test_timeout_and_cancellation_restart_without_stale_replies(self):
        with self.assertRaises(asyncio.TimeoutError):
            await self.client.transcribe(b"wait")
        self.assertFalse(self.client.is_ready)
        self.assertEqual((await self.client.transcribe(b"recovered"))["text"], "recovered")
        task = asyncio.create_task(self.client.transcribe(b"wait"))
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual((await self.client.transcribe(b"next"))["text"], "next")


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_pipeline_setup_live_frames_and_graceful_final_flush(self):
        frames = []
        partial_arrived = asyncio.Event()

        class Sink(FrameProcessor):
            async def process_frame(self, frame: Frame, direction: FrameDirection):
                await super().process_frame(frame, direction)
                frames.append(frame)
                if isinstance(frame, InterimTranscriptionFrame):
                    partial_arrived.set()
                await self.push_frame(frame, direction)

        stt = WhisperKitSTTService(client=FakeClient(), interim_interval_secs=0.1)
        worker = PipelineWorker(Pipeline([stt, Sink()]),
                                params=PipelineParams(audio_in_sample_rate=16000))
        runner = PipelineRunner(handle_sigint=False)
        task = asyncio.create_task(runner.run(worker))
        try:
            await worker.queue_frame(VADUserStartedSpeakingFrame())
            for _ in range(3):
                await worker.queue_frame(InputAudioRawFrame(b"\x01\0" * 8000, 16000, 1))
                await asyncio.sleep(0.12)
            await asyncio.wait_for(partial_arrived.wait(), 3)
            self.assertFalse(any(isinstance(f, TranscriptionFrame) for f in frames))
            # Ending with an active microphone segment must flush the final text.
            await worker.stop_when_done()
            await asyncio.wait_for(task, 3)
            finals = [f for f in frames if isinstance(f, TranscriptionFrame)]
            self.assertEqual(len(finals), 1)
            self.assertEqual(finals[0].text, "Hello world.")
        finally:
            if not task.done():
                await worker.cancel()
                await task


if __name__ == "__main__":
    unittest.main()
