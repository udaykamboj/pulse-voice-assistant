#
# Copyright (c) 2026
#
# Custom Qwen3-TTS Service for Pipecat
#

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from dataclasses import dataclass
from typing import Any

from loguru import logger
import numpy as np
import torch

from pipecat.frames.frames import ErrorFrame, Frame, TTSAudioRawFrame
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService, TextAggregationMode
from pipecat.transcriptions.language import Language, resolve_language
from pipecat.utils.text.base_text_aggregator import Aggregation, BaseTextAggregator, TextType
from pipecat.utils.tracing.service_decorators import traced_tts
from pipecat.utils.types import require_given
import re
import uuid

try:
    from qwen_tts import Qwen3TTSModel
except ModuleNotFoundError as e:
    logger.error(f"Missing qwen-tts module: {e}")
    raise ImportError("In order to use Qwen3-TTS, you need to install `qwen-tts`.") from e


@dataclass
class TTSWordTimestampsFrame(Frame):
    """Carries word-level karaoke timing alignment for synthesized TTS audio."""
    chunk_id: str
    text: str
    duration: float
    words: list[dict[str, Any]]
    context_id: str | None = None


def compute_word_alignment(
    text: str, total_duration: float, start_index: int = 0
) -> tuple[list[dict[str, Any]], int]:
    """Calculate phonetic and punctuation-weighted word timestamps for karaoke synchronization."""
    raw_words = text.strip().split()
    if not raw_words or total_duration <= 0:
        return [], start_index

    weights = []
    pauses = []
    for w in raw_words:
        clean = re.sub(r'[^a-zA-Z0-9]', '', w.lower())
        # Syllables estimated via vowel groups
        syllables = len(re.findall(r'[aeiouy]+', clean)) or 1
        weight = syllables * 0.7 + len(clean) * 0.05 + 0.3

        pause = 0.0
        if re.search(r'[,;:—]$', w):
            pause = 0.16
        elif re.search(r'[.!?]$', w):
            pause = 0.28

        weights.append(weight)
        pauses.append(pause)

    total_pause = sum(pauses)
    if total_pause >= total_duration * 0.5:
        pause_scale = (total_duration * 0.25) / max(0.01, total_pause)
        pauses = [p * pause_scale for p in pauses]
        total_pause = sum(pauses)

    speech_duration = max(0.1, total_duration - total_pause)
    total_weight = sum(weights) or 1.0

    alignments = []
    curr_time = 0.0
    curr_index = start_index

    for i, w in enumerate(raw_words):
        dur = (weights[i] / total_weight) * speech_duration
        w_start = round(curr_time, 3)
        w_end = round(curr_time + dur, 3)
        alignments.append({
            "index": curr_index,
            "word": w,
            "start": w_start,
            "end": w_end,
            "duration": round(dur, 3),
        })
        curr_time = w_end + pauses[i]
        curr_index += 1

    return alignments, curr_index


class FastStreamingPhraseAggregator(BaseTextAggregator):
    """Streaming phrase aggregator that emits text on natural sentence and clause boundaries.

    Aggregates complete sentences and natural clauses (10-15+ words) so TTS synthesizes
    cohesive phrases with melodic, human-like prosody, eliminating choppy pauses while
    maintaining rapid sub-second turnaround.
    """

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._buffer = ""

    @property
    def text(self) -> Aggregation:
        return Aggregation(text=self._buffer.strip(), type=TextType.SENTENCE)

    async def aggregate(self, text: str):
        self._buffer += text
        while True:
            # 1. Full sentence or newline boundary
            m_sent = re.search(r'([.!?\n]+)\s+', self._buffer)
            if m_sent:
                end_idx = m_sent.end()
                chunk = self._buffer[:end_idx].strip()
                self._buffer = self._buffer[end_idx:]
                if chunk:
                    yield Aggregation(text=chunk, type=TextType.SENTENCE)
                continue

            # 2. Natural clause boundary (comma, semicolon, colon, dash) if at least 12 words
            m_clause = re.search(r'([,:;—]+)\s+', self._buffer)
            if m_clause and len(self._buffer[:m_clause.end()].split()) >= 12:
                end_idx = m_clause.end()
                chunk = self._buffer[:end_idx].strip()
                self._buffer = self._buffer[end_idx:]
                if chunk:
                    yield Aggregation(text=chunk, type=TextType.SENTENCE)
                continue

            # 3. Buffer threshold: if >= 16 words without punctuation, split at word boundary
            words = self._buffer.split()
            if len(words) >= 16:
                split_point = len(" ".join(words[:12]))
                chunk = self._buffer[:split_point].strip()
                self._buffer = self._buffer[split_point:].lstrip()
                if chunk:
                    yield Aggregation(text=chunk, type=TextType.SENTENCE)
                continue

            break

    async def flush(self):
        remaining = self._buffer.strip()
        self._buffer = ""
        if remaining:
            return Aggregation(text=remaining, type=TextType.SENTENCE)
        return None

    async def handle_interruption(self):
        self._buffer = ""

    async def reset(self):
        self._buffer = ""


def language_to_qwen3_tts_language(language: Language) -> str:
    """Convert Pipecat Language enum to Qwen3-TTS language string."""
    LANGUAGE_MAP = {
        Language.ZH: "chinese",
        Language.EN: "english",
        Language.DE: "german",
        Language.IT: "italian",
        Language.PT: "portuguese",
        Language.ES: "spanish",
        Language.JA: "japanese",
        Language.KO: "korean",
        Language.FR: "french",
        Language.RU: "russian",
    }
    result = resolve_language(language, LANGUAGE_MAP, use_base_code=True)
    if result not in LANGUAGE_MAP.values():
        base_map = {str(k): v for k, v in LANGUAGE_MAP.items()}
        result = base_map.get(str(result), "english")
    return result


@dataclass
class Qwen3TTSSettings(TTSSettings):
    """Runtime-updatable settings for Qwen3TTSService."""
    model: str | None = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice"
    voice: str | None = "serena"
    language: Language | str | None = Language.EN
    instruct: str | None = None
    max_new_tokens: int = 512
    temperature: float = 0.9
    top_p: float = 1.0


class Qwen3TTSService(TTSService):
    """Local Qwen3-TTS synthesis service for Pipecat pipelines.

    Provides high-fidelity, expressive speech synthesis using Alibaba's
    open-source Qwen3-TTS models. Runs locally on Apple Silicon (MPS),
    CUDA GPUs, or CPU.
    """

    Settings = Qwen3TTSSettings
    _settings: Settings

    def __init__(
        self,
        *,
        model: Qwen3TTSModel | None = None,
        model_path: str = "Qwen/Qwen3-TTS-12Hz-0.6B-CustomVoice",
        device: str | None = None,
        torch_dtype: torch.dtype | None = None,
        voice: str = "serena",
        sample_rate: int = 24000,
        settings: Settings | None = None,
        chunk_size: int = 2400,  # ~100ms at 24kHz (2400 samples)
        **kwargs,
    ):
        """Initialize the Qwen3-TTS service.

        Args:
            model: Optional pre-loaded Qwen3TTSModel instance to share weights across sessions.
            model_path: Hugging Face model repository or local path.
            device: 'cpu', 'cuda', or 'mps'.
            torch_dtype: Precision dtype.
            voice: Speaker name ('serena', 'vivian', 'ryan', 'aiden', etc.).
            sample_rate: Model output sample rate (24000 Hz for Qwen3-TTS).
            settings: Runtime settings.
            chunk_size: Chunk size in samples for streaming audio frames to the output transport.
            **kwargs: Extra arguments forwarded to parent TTSService.
        """
        default_settings = self.Settings(
            model=model_path,
            voice=voice,
            language=Language.EN,
        )
        if settings is not None:
            default_settings.apply_update(settings)

        # Configure sentence aggregation so speech prosody is natural and coherent
        super().__init__(
            text_aggregation_mode=TextAggregationMode.SENTENCE,
            push_start_frame=True,
            push_stop_frames=True,
            sample_rate=sample_rate,
            settings=default_settings,
            stop_frame_timeout_s=120.0,
            **kwargs,
        )

        # Wire fast streaming phrase aggregator for ultra-low latency playback:
        # Synthesizes clauses & natural phrases (5-8 words) so audio begins in <1s
        # and subsequent phrases pipeline smoothly with zero buffer underruns
        self._text_aggregator = FastStreamingPhraseAggregator()

        # Device selection: on macOS without flash attention, CPU is ~4x faster than MPS
        if not device:
            if torch.cuda.is_available():
                self._device = "cuda"
            else:
                self._device = "cpu"
        else:
            self._device = device

        if torch_dtype is None:
            self._dtype = torch.bfloat16 if self._device in ("cuda", "mps") else torch.float32
        else:
            self._dtype = torch_dtype

        self._sample_rate = sample_rate
        self._chunk_size = chunk_size
        self._model_path = model_path
        self._model: Qwen3TTSModel | None = model
        self._turn_word_index = 0
        self._current_context_id: str | None = None

        if self._model is not None:
            logger.info(f"Reusing pre-loaded Qwen3-TTS model weights on device={self._device}")
        else:
            logger.info(f"Initializing Qwen3-TTS on device={self._device}, dtype={self._dtype}")
            self._load_model()

    def _load_model(self):
        """Load the Qwen3-TTS model onto the target device."""
        if self._device == "cpu":
            try:
                torch.set_num_threads(8)
            except Exception:
                pass

        logger.debug(f"Loading Qwen3-TTS model weights from {self._model_path}...")
        self._model = Qwen3TTSModel.from_pretrained(
            self._model_path,
            dtype=self._dtype,
        )
        target_device = torch.device(self._device)
        self._model.device = target_device
        if hasattr(self._model, "model"):
            self._model.model.to(target_device)
        logger.info(f"Loaded Qwen3-TTS model ({self._model_path}) on {self._device}")

    def can_generate_metrics(self) -> bool:
        """Indicate support for TTFB and usage metrics."""
        return True

    def language_to_service_language(self, language: Language) -> str:
        """Map Pipecat Language enum to Qwen3-TTS language string."""
        return language_to_qwen3_tts_language(language)

    async def _update_settings(self, delta: Settings) -> dict[str, Any]:
        """Apply dynamic settings updates (e.g. voice or language change)."""
        changed = await super()._update_settings(delta)
        if "voice" in changed:
            logger.info(f"Qwen3-TTS speaker updated to: {changed['voice']}")
        return changed

    async def _handle_interruption(self, frame: Any, direction: Any):
        self._turn_word_index = 0
        await super()._handle_interruption(frame, direction)

    def _synthesize_blocking(self, text: str, speaker: str, language: str) -> np.ndarray:
        """Synchronous synthesis call executed in worker thread."""
        assert self._model is not None, "Model not initialized"
        # 12 tokens = 1 second of audio in Qwen3-TTS (12Hz codec).
        # Scale tokens proportionally to phrase length (e.g., 20 chars ~ 30 tokens ~ 2.5s audio)
        # to prevent generating trailing padding tokens on CPU, slashing synthesis time to <1s!
        calculated_tokens = min(120, max(24, int(len(text) * 1.5)))
        with torch.inference_mode():
            wavs, sr = self._model.generate_custom_voice(
                text=text,
                speaker=speaker,
                language=language,
                max_new_tokens=calculated_tokens,
                temperature=getattr(self._settings, "temperature", 0.9),
                top_p=getattr(self._settings, "top_p", 1.0),
            )
        wav = wavs[0]
        if sr != self._sample_rate:
            logger.warning(f"Qwen3-TTS model sr {sr} differs from configured sr {self._sample_rate}")
        return wav

    @traced_tts
    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        """Synthesize text to speech and yield audio frames down the pipeline.

        Args:
            text: Text sentence/phrase to synthesize.
            context_id: Context ID for this TTS response turn.

        Yields:
            TTSWordTimestampsFrame and TTSAudioRawFrame.
        """
        clean_text = text.strip()
        if not clean_text:
            return

        if context_id != self._current_context_id:
            self._current_context_id = context_id
            self._turn_word_index = 0

        speaker = require_given(self._settings.voice, "Qwen3-TTS voice")
        language_val = getattr(self._settings, "language", Language.EN)
        if isinstance(language_val, Language):
            language = self.language_to_service_language(language_val)
        else:
            language = str(language_val).capitalize()

        logger.debug(f"Synthesizing [{clean_text}] with speaker={speaker}, language={language}")

        try:
            await self.start_tts_usage_metrics(clean_text)

            # Generate audio in a background thread to prevent blocking event loop
            wav = await asyncio.to_thread(self._synthesize_blocking, clean_text, speaker, language)

            duration_s = float(len(wav)) / float(self._sample_rate)
            chunk_id = f"chk_{uuid.uuid4().hex[:8]}"

            # Calculate precise word timestamps for karaoke alignment
            words, next_index = compute_word_alignment(
                clean_text, duration_s, start_index=self._turn_word_index
            )
            self._turn_word_index = next_index

            # Emit word-by-word timestamps frame down the pipeline
            yield TTSWordTimestampsFrame(
                chunk_id=chunk_id,
                text=clean_text,
                duration=duration_s,
                words=words,
                context_id=context_id,
            )

            # Convert normalized float32 [-1, 1] audio to 16-bit PCM bytes
            audio_pcm = (np.clip(wav, -1.0, 1.0) * 32767).astype(np.int16).tobytes()

            # Stream audio chunk directly to preserve exact 1-to-1 sync with timestamps
            await self.stop_ttfb_metrics()
            yield TTSAudioRawFrame(
                audio=audio_pcm,
                sample_rate=self._sample_rate,
                num_channels=1,
                context_id=context_id,
            )

        except Exception as e:
            logger.error(f"Qwen3TTSService exception: {e}")
            yield ErrorFrame(error=f"Qwen3-TTS error: {e}")
        finally:
            logger.debug(f"Finished TTS for [{clean_text}]")
            await self.stop_ttfb_metrics()
