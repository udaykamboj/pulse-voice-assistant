# Real-Time AI Voice Assistant

A real-time, conversational voice pipeline built with **[Pipecat](https://github.com/pipecat-ai/pipecat)**, powered by **[WhisperKit + Whisper large-v3](https://github.com/argmaxinc/argmax-oss-swift)** for local on-device Speech-to-Text (STT), **[OpenRouter](https://openrouter.ai/)** for streaming Large Language Model (LLM) inference, and **[Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)** for expressive, high-fidelity local Text-to-Speech (TTS).

---

## Architecture Overview

```
                      ┌────────────────────────────────────────┐
                      │            Audio Input                 │
                      │  (LocalAudioTransport / Microphone)    │
                      └──────────────────┬─────────────────────┘
                                         │ 16kHz PCM
                                         ▼
                      ┌────────────────────────────────────────┐
                      │          Silero VAD Processor          │
                      │     (Turn detection, stop: 350ms)      │
                      └──────────────────┬─────────────────────┘
                                         │ VAD Events + Audio
                                         ▼
                      ┌────────────────────────────────────────┐
                      │          WhisperKit large-v3 STT Service         │
                      │  (On-device Core ML, live partial text)   │
                      └──────────────────┬─────────────────────┘
                                         │ Interim + final transcription
                                         ▼
                      ┌────────────────────────────────────────┐
                      │         User Context Aggregator        │
                      │     (Turn & context accumulation)      │
                      └──────────────────┬─────────────────────┘
                                         │ LLMContext
                                         ▼
                      ┌────────────────────────────────────────┐
                      │         OpenRouter LLM Service         │
                      │  (Streaming OpenAI-compatible API)     │
                      └──────────────────┬─────────────────────┘
                                         │ LLMTextFrame (tokens)
                                         ▼
                      ┌────────────────────────────────────────┐
                      │           Qwen3-TTS Service            │
                      │  (Sentence aggregation, 24kHz audio)   │
                      └──────────────────┬─────────────────────┘
                                         │ TTSAudioRawFrame
                                         ▼
                      ┌────────────────────────────────────────┐
                      │           Audio Output                 │
                      │   (LocalAudioTransport / Speaker)      │
                      └──────────────────┬─────────────────────┘
                                         │ Output Audio
                                         ▼
                      ┌────────────────────────────────────────┐
                      │      Assistant Context Aggregator      │
                      │   (Records actual spoken assistant turn)│
                      └────────────────────────────────────────┘
```

### Key Technical Pillars

1. **Live Speech Recognition (STT):**
   - Uses WhisperKit with the full `openai_whisper-large-v3` Core ML model on Apple Silicon.
   - The browser continuously sends 16 kHz mono PCM. Silero VAD gates speech; live partial text appears while you speak and a final transcript is produced after a pause.
   - Two persistent Swift workers keep models resident: WhisperKit tiny streams live draft tokens while WhisperKit large-v3 produces accurate final text and word timestamps. Live previews keep running while a previous final is decoding. Live decoding uses a rolling 25-second window and skips updates while busy; final decoding covers the entire utterance.
   - Partial text can change. Actual update speed depends on your Mac and model inference time; `WHISPERKIT_INTERIM_INTERVAL=0.25` sets the minimum interval, not a latency guarantee.
   - Speech recognition stays on-device. LLM and Cartesia TTS still use their configured cloud services.

2. **Expressive Speech Generation (TTS):**
   - Custom `Qwen3TTSService` integrating Alibaba's **Qwen3-TTS** model family (`Qwen3-TTS-12Hz-0.6B-CustomVoice`).
   - Hardware accelerated on Apple Silicon **MPS** (Metal Performance Shaders) using `bfloat16`.
   - Native support for multiple human voices: `serena` (warm female), `vivian` (bright female), `ryan` (casual male), `aiden` (clear male), `eric` (dynamic male), `dylan`, `uncle_fu`, `ono_anna`, `sohee`.
   - Streaming ~100ms audio chunks with sentence boundary aggregation for natural prosody.

3. **Intelligent Streaming Conversations (LLM):**
   - Connects to **OpenRouter** using Pipecat's `OpenAILLMService`.
   - Fully streaming responses (`LLMTextFrame`) minimize Time-to-First-Byte (TTFB).
   - Optimized for fast conversational models (e.g. `openai/gpt-4o-mini`, `google/gemini-2.0-flash-001`, `meta-llama/llama-3.3-70b-instruct`).

4. **Smooth Interruption & Barge-In Handling:**
   - Powered by Silero VAD with smart turn analysis.
   - When the user begins speaking while the assistant is talking, Pipecat immediately propagates an `InterruptionFrame`, flushing buffers, clearing ongoing TTS generation, and returning the microphone to the user.

---

## Project Structure

```
/Users/udaykamboj/voice/
├── src/
│   ├── services/
│   │   ├── __init__.py
│   │   └── qwen_tts_service.py      # Custom Pipecat TTSService for Qwen3-TTS
│   ├── config.py                    # Environment and assistant configuration
│   ├── pipeline.py                  # Core pipeline factory (STT, LLM, TTS, VAD)
│   └── bot.py                       # Main application entry point (live mic & speaker)
├── test_voice_pipeline.py           # Automated end-to-end test suite
├── pyproject.toml                   # Project metadata and dependencies
├── .env.example                     # Environment template
└── README.md                        # Documentation
```

---

## Prerequisites

- **macOS 14+ on Apple Silicon**, with Xcode command line tools and Swift 5.10+ for the WhisperKit worker.
- **Python 3.12** (or 3.10+).
- **System Audio Dependencies:**
  - On macOS (Homebrew):
    ```bash
    brew install portaudio sox
    ```
  - On Ubuntu/Debian:
    ```bash
    sudo apt-get install portaudio19-dev sox libsox-fmt-all
    ```

---

## Installation & Setup

1. **Create and activate the virtual environment using `uv`:**
   ```bash
   uv venv --python 3.12 .venv
   source .venv/bin/activate
   ```

2. **Install project dependencies:**
   ```bash
   uv pip install -e .
   ```

3. **Configure Environment Variables:**
   Copy `.env.example` to `.env`:
   ```bash
   cp .env.example .env
   ```
   Open `.env` and set your OpenRouter API key:
   ```env
   OPENROUTER_API_KEY=sk-or-v1-your-key-here
   OPENROUTER_MODEL=openai/gpt-4o-mini
   QWEN_VOICE=serena
   ```

---

## Build and prepare WhisperKit

```bash
swift build -c release --package-path native/WhisperKitSTT
```

The first server or CLI launch downloads large-v3 and specializes its Core ML models. Allow several minutes and several GB of free disk space. Models and tokenizers are cached in `data/whisperkit/`; subsequent sessions reuse them. Each worker uses a complete cached model directly; the preview worker also warms its decoder before announcing readiness. The server preloads shared preview and final workers before accepting sessions. The first run also downloads the small preview model.

```env
WHISPERKIT_MODEL=openai_whisper-large-v3
WHISPERKIT_LANGUAGE=en
WHISPERKIT_PREVIEW_MODEL=openai_whisper-tiny
WHISPERKIT_INTERIM_INTERVAL=0.25
```

Use an empty language for automatic detection. Set `WHISPERKIT_MODEL_PATH` to an existing Core ML model directory to skip model downloads. `WHISPERKIT_BINARY` and `WHISPERKIT_CACHE_DIR` override the worker and cache locations. `openai_whisper-large-v3_947MB` is an optional compressed large-v3 variant; the default is the full model.

For the browser UI:

```bash
.venv/bin/python -m uvicorn src.web.server:app --host 127.0.0.1 --port 7860
```

Open http://127.0.0.1:7860 and enable the microphone. Live text appears in the conversation, then is corrected and finalized after you pause. WebSocket transcript events include `words` with start/end seconds relative to the utterance.

Run the focused streaming/protocol checks without downloading models:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_whisperkit_stt.py'
node tests/test_live_transcription.cjs
```

## Running the Verification Test Suite

Run the automated end-to-end verification suite:
```bash
python test_voice_pipeline.py
```

This script exercises:
- **Test 1:** WhisperKit large-v3 STT standalone on-device transcription.
- **Test 2:** Qwen3-TTS standalone speech synthesis with audio verification saved to `qwen3_tts_test_output.wav`.
- **Test 3:** Complete end-to-end pipeline (Mock audio input → VAD detection → WhisperKit large-v3 STT → Context Aggregator → LLM response → Qwen3-TTS audio output).
- **Test 4:** Interruption & barge-in handling.

---

## Running the Live Voice Assistant

Start the interactive assistant using your system's default microphone and speakers:

```bash
python -m src.bot
```

### CLI Options

You can customize parameters directly from the command line:

```bash
# Choose a different Qwen3 voice
python -m src.bot --voice vivian

# Choose a male voice
python -m src.bot --voice aiden

# Use a different OpenRouter model
python -m src.bot --llm-model google/gemini-2.0-flash-001

# Force CPU inference instead of Apple Silicon MPS
python -m src.bot --device cpu
```

---

## Performance Tuning & Tips

- **Apple Silicon Acceleration:** `Qwen3TTSService` automatically detects `mps` and uses `torch.bfloat16` to deliver real-time factor ~1.0 with robust numerical stability.
- **Voice Selection:** `serena` and `vivian` provide expressive, high-clarity female timbres; `aiden` and `ryan` provide clear male timbres.
- **VAD Thresholds:** `SileroVADAnalyzer` is configured with `stop_secs=0.35`. If you speak with longer pauses between thoughts, increase `stop_secs` to `0.5` in `src/pipeline.py`.
