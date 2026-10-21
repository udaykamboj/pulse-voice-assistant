# Real-Time AI Voice Assistant

A real-time, conversational voice pipeline built with **[Pipecat](https://github.com/pipecat-ai/pipecat)**, powered by **[Moonshine](https://github.com/moonshine-ai/moonshine)** for local on-device Speech-to-Text (STT), **[OpenRouter](https://openrouter.ai/)** for streaming Large Language Model (LLM) inference, and **[Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS)** for expressive, high-fidelity local Text-to-Speech (TTS).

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
                      │          Moonshine STT Service         │
                      │  (On-device ONNX Runtime, ~80ms ASR)   │
                      └──────────────────┬─────────────────────┘
                                         │ TranscriptionFrame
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

1. **Ultra-Low Latency Speech Recognition (STT):**
   - Uses **Moonshine** (`moonshine-voice` ONNX Runtime engine).
   - Runs locally on CPU with zero cloud latency and no external API keys required.
   - Benchmark: Transcribes an utterance in ~80 milliseconds on macOS.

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

- **macOS** (Apple Silicon M1/M2/M3/M4 recommended) or **Linux / Windows** with CUDA.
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

## Running the Verification Test Suite

Run the automated end-to-end verification suite:
```bash
python test_voice_pipeline.py
```

This script exercises:
- **Test 1:** Moonshine STT standalone on-device transcription.
- **Test 2:** Qwen3-TTS standalone speech synthesis with audio verification saved to `qwen3_tts_test_output.wav`.
- **Test 3:** Complete end-to-end pipeline (Mock audio input → VAD detection → Moonshine STT → Context Aggregator → LLM response → Qwen3-TTS audio output).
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
