"""FastAPI Web Server providing a real-time browser UI for the Pipecat Voice Assistant."""

import asyncio
import json
import os
import contextlib
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.runner import PipelineRunner
from pipecat.transcriptions.language import Language

from src.config import load_config, AssistantConfig
from src.pipeline import create_voice_pipeline
from src.services.qwen_tts_service import Qwen3TTSService
from src.services.whisperkit_stt import WhisperKitClient
from src.web.browser_transport import BrowserTransport
from qwen_tts import Qwen3TTSModel
from uuid import uuid4
import torch

# Global shared model weights so neural weights stay resident in memory
_shared_model: Qwen3TTSModel | None = None
_config: AssistantConfig = load_config()
_shared_stt: WhisperKitClient | None = None
_shared_preview_stt: WhisperKitClient | None = None


async def close_after_worker(worker_task, websocket):
    """A connected browser must never keep sending turns to a stopped pipeline."""
    try:
        await asyncio.shield(worker_task)
    except asyncio.CancelledError:
        return
    except Exception:
        logger.warning("Voice pipeline ended with an error")
    try:
        await websocket.close(code=1012)  # Browser's reconnect path creates a fresh session.
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Keep WhisperKit resident; optionally preload local Qwen3-TTS."""
    # Third-party debug logs can include raw speech/TTS text. The browser's
    # normalized error observer remains active; conversation logging does not.
    logger.disable("pipecat")
    global _shared_model, _shared_stt, _shared_preview_stt
    _shared_stt = WhisperKitClient(
        model=_config.whisperkit_model, binary=_config.whisperkit_binary,
        model_path=_config.whisperkit_model_path, cache_dir=_config.whisperkit_cache_dir,
        warmup=True, compute_units=os.getenv("WHISPERKIT_FINAL_COMPUTE_UNITS", "gpu_encoder"),
        decode_timeout=20,
    )
    _shared_preview_stt = WhisperKitClient(
        model=_config.whisperkit_preview_model, binary=_config.whisperkit_binary,
        cache_dir=_config.whisperkit_cache_dir, warmup=True,
    )
    async def warm_microphone():
        try:
            await asyncio.gather(_shared_stt.start(), _shared_preview_stt.start())
        except Exception:
            logger.warning("Microphone warm-up failed; typed conversation remains available")
    microphone_warmup = asyncio.create_task(warm_microphone())
    try:
        # The voice models load in the background. Typed chat must not wait for
        # Core ML specialization, either at server start or after STT recovery.
        if _config.tts_engine == "qwen":
            logger.info("Server starting up: Pre-loading Qwen3-TTS weights...")
            device = _config.qwen_device or ("cuda" if torch.cuda.is_available() else "cpu")
            dtype = torch.bfloat16 if device in ("cuda", "mps") else torch.float32

            if device == "cpu":
                try:
                    torch.set_num_threads(8)
                except Exception:
                    pass

            _shared_model = Qwen3TTSModel.from_pretrained(
                _config.qwen_model_path,
                dtype=dtype,
            )
            target_device = torch.device(device)
            _shared_model.device = target_device
            if hasattr(_shared_model, "model"):
                _shared_model.model.to(target_device)

            logger.info(f"Qwen3-TTS ready on {device}. Starting web server...")
        else:
            logger.info(f"Server starting up: Using Cartesia Sonic TTS ({_config.cartesia_model}) with instant cloud synthesis...")
        yield
    finally:
        microphone_warmup.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await microphone_warmup
        await _shared_stt.close()
        await _shared_preview_stt.close()
        logger.info("Shutting down server...")


app = FastAPI(title="Pipecat Real-Time Voice Assistant", lifespan=lifespan)

# Allow CORS for localhost testing
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
static_dir = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(static_dir, exist_ok=True)
app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/")
async def get_index():
    """Serve the single-page application."""
    index_path = os.path.join(static_dir, "index.html")
    if os.path.exists(index_path):
        return FileResponse(index_path)
    return JSONResponse({"status": "Voice assistant server running. UI not found."})


@app.get("/api/config")
async def get_config():
    """Return pipeline configuration and available voices."""
    has_key = bool(
        _config.openrouter_api_key.strip()
        and _config.openrouter_api_key.strip() not in ("your_openrouter_api_key_here", "placeholder_openrouter_key")
    )
    agent_mode = getattr(_config, "agent_mode", "pulse")
    if _config.tts_engine == "cartesia":
        return {
            "pipeline": "WhisperKit + Pulse (LightAgent) + Cartesia Sonic",
            "agent_mode": agent_mode,
            "stt_model": f"WhisperKit ({_config.whisperkit_model}) · Live",
            "stt_streaming": True,
            "stt_ready": bool(_shared_stt and _shared_stt.is_ready),
            "stt_preview_model": _config.whisperkit_preview_model,
            "llm_model": _config.openrouter_model,
            "tts_model": f"Cartesia Sonic ({_config.cartesia_model})",
            "current_voice": _config.cartesia_voice,
            "supported_voices": [
                {"id": "30894953-bcce-41fe-892c-15ce19c843ff", "name": "Parker", "gender": "Male", "desc": "Supportive Pal (Warm & Friendly)"},
                {"id": "f786b574-daa5-4673-aa0c-cbe3e8534c02", "name": "Katie", "gender": "Female", "desc": "Friendly Fixer (Clear & Articulate)"},
                {"id": "3945925b-9143-4b7d-9ab5-cc4878001106", "name": "Max", "gender": "Male", "desc": "Conversational Support (Engaging)"},
                {"id": "e07c00bc-4134-4eae-9ea4-1a55fb45746b", "name": "Brooke", "gender": "Female", "desc": "Confident & Warm"},
                {"id": "3a01612e-07da-4a85-bba8-ce10481df477", "name": "Gareth", "gender": "Male", "desc": "Conversational Specialist"},
                {"id": "6c756032-11c3-4be8-a120-74f9673fb700", "name": "Harlow", "gender": "Female", "desc": "Warm Professional"},
                {"id": "694f9389-aac1-45b6-b726-9d9369183238", "name": "Sarah", "gender": "Female", "desc": "Calm & Mindful"},
                {"id": "87748186-23bb-4158-a1eb-332911b0b708", "name": "Alaric", "gender": "Male", "desc": "Wise & Expressive"},
            ],
            "has_openrouter_key": has_key,
        }
    return {
        "pipeline": "WhisperKit + Pulse (LightAgent) + Qwen3-TTS",
        "agent_mode": agent_mode,
        "stt_model": f"WhisperKit ({_config.whisperkit_model}) · Live",
        "stt_streaming": True,
        "stt_ready": bool(_shared_stt and _shared_stt.is_ready),
        "stt_preview_model": _config.whisperkit_preview_model,
        "llm_model": _config.openrouter_model,
        "tts_model": "Qwen3-TTS (0.6B)",
        "current_voice": _config.qwen_voice,
        "supported_voices": [
            {"id": "serena", "name": "Serena", "gender": "Female", "desc": "Warm & Natural"},
            {"id": "vivian", "name": "Vivian", "gender": "Female", "desc": "Bright & Expressive"},
            {"id": "aiden", "name": "Aiden", "gender": "Male", "desc": "Clear & Articulate"},
            {"id": "ryan", "name": "Ryan", "gender": "Male", "desc": "Casual & Conversational"},
            {"id": "eric", "name": "Eric", "gender": "Male", "desc": "Dynamic & Confident"},
            {"id": "dylan", "name": "Dylan", "gender": "Male", "desc": "Friendly"},
            {"id": "uncle_fu", "name": "Uncle Fu", "gender": "Male", "desc": "Mature"},
            {"id": "ono_anna", "name": "Ono Anna", "gender": "Female", "desc": "Japanese Accent"},
            {"id": "sohee", "name": "Sohee", "gender": "Female", "desc": "Korean Accent"},
        ],
        "has_openrouter_key": has_key,
    }


@app.post("/api/config")
async def update_config(payload: dict):
    """Update runtime configuration dynamically (TTS voice, agent mode, etc.)."""
    global _config
    updated = {}
    if "voice" in payload or "qwen_voice" in payload:
        voice = payload.get("voice") or payload.get("qwen_voice")
        if _config.tts_engine == "cartesia":
            _config.cartesia_voice = voice
            updated["cartesia_voice"] = voice
        else:
            _config.qwen_voice = voice
            updated["qwen_voice"] = voice

    if "agent_mode" in payload:
        mode = payload.get("agent_mode")
        if mode in ("pulse", "hybrid"):
            _config.agent_mode = "pulse"
            updated["agent_mode"] = "pulse"
        else:
            return JSONResponse({"error": "This browser is configured for Pulse."}, status_code=400)

    return {"status": "ok", "updated": updated}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """Handle interactive browser sessions over WebSocket."""
    await websocket.accept()
    session_id = f"sess_{uuid4().hex[:10]}"
    logger.info(f"New browser client connected via WebSocket (session='{session_id}').")

    # Initialize composite browser transport
    transport = BrowserTransport(websocket, sample_rate_out=_config.output_sample_rate)

    # Dedicated TTS FrameProcessor for this session if using local Qwen3-TTS
    session_tts = None
    if _config.tts_engine == "qwen":
        device = _config.qwen_device or ("cuda" if torch.cuda.is_available() else "cpu")
        session_tts = Qwen3TTSService(
            model=_shared_model,
            voice=_config.qwen_voice,
            device=device,
            sample_rate=_config.output_sample_rate,
        )

    # State getter callback for agent tools
    def get_current_app_state():
        return {
            "status": "connected",
            "session_id": session_id,
            "agent_mode": getattr(_config, "agent_mode", "hybrid"),
            "tts_engine": _config.tts_engine,
            "voice": _config.cartesia_voice if _config.tts_engine == "cartesia" else _config.qwen_voice,
            "model": _config.openrouter_model,
            "input_sample_rate": _config.input_sample_rate,
            "stt": f"WhisperKit {_config.whisperkit_model} (on-device live STT)",
            "output_sample_rate": _config.output_sample_rate,
        }

    tts_holder = [None]

    async def update_pipeline_voice(voice_id: str):
        if _config.tts_engine == "cartesia":
            _config.cartesia_voice = voice_id
        else:
            _config.qwen_voice = voice_id

        target_tts = tts_holder[0] or session_tts
        if target_tts:
            try:
                if hasattr(target_tts, "set_voice"):
                    await target_tts.set_voice(voice_id)
                elif hasattr(target_tts, "_settings"):
                    target_tts._settings.voice = voice_id
                logger.info(f"Dynamically switched pipeline voice to '{voice_id}' via agent tool.")
            except Exception as e:
                logger.error(f"Error setting TTS voice via agent tool: {e}")

        try:
            await websocket.send_text(
                json.dumps({"type": "voice_updated", "voice": voice_id})
            )
        except Exception:
            pass

    # Build Pipecat pipeline
    worker, context = create_voice_pipeline(
        transport=transport,
        config=_config,
        custom_tts=session_tts,
        session_id=session_id,
        app_state_getter=get_current_app_state,
        voice_updater=update_pipeline_voice,
        stt_client=_shared_stt,
        stt_preview_client=_shared_preview_stt,
    )
    llm_instance = getattr(worker, "_llm_service", None)
    tts_instance = getattr(worker, "_tts_service", None)
    tts_holder[0] = tts_instance
    stt_instance = getattr(worker, "_stt_service", None)

    runner = PipelineRunner(handle_sigint=False)
    worker_task = asyncio.create_task(runner.run(worker))
    connection_monitor = asyncio.create_task(close_after_worker(worker_task, websocket))

    audio_packet_count = 0
    is_injecting_test = False
    try:
        while True:
            msg = await websocket.receive()
            if msg["type"] == "websocket.disconnect":
                break

            if "bytes" in msg and msg["bytes"]:
                # Binary audio from user's microphone (16kHz PCM)
                if is_injecting_test:
                    # Ignore incoming mic packets during test audio injection so streams do not collide
                    continue
                audio_packet_count += 1
                pcm = msg["bytes"]
                if len(pcm) % 2 != 0:
                    pcm = pcm[:-1]
                if audio_packet_count % 100 == 1:
                    import numpy as np
                    samples = np.frombuffer(pcm, dtype=np.int16)
                    max_amp = int(np.max(np.abs(samples))) if len(samples) > 0 else 0
                    rms = float(np.sqrt(np.mean(samples.astype(np.float32)**2))) if len(samples) > 0 else 0.0
                    logger.debug(f"Audio stream active: packet #{audio_packet_count} ({len(pcm)} bytes, peak={max_amp}, rms={rms:.1f})")
                await transport.input().push_browser_audio(pcm)

            elif "text" in msg and msg["text"]:
                data = json.loads(msg["text"])
                msg_type = data.get("type")

                if msg_type == "text":
                    # Direct typed text message from UI
                    user_text = data.get("text", "").strip()
                    if user_text:
                        logger.info("Received a typed user turn")
                        await transport.input().push_user_text(user_text)

                elif msg_type == "interrupt":
                    # User clicked interrupt button
                    await transport.input().trigger_interruption()

                elif msg_type == "mic_muted":
                    # Client toggled microphone mute
                    is_muted = bool(data.get("muted", False))
                    transport.input().set_muted(is_muted)
                    logger.info(f"WebSocket client mic mute updated: {is_muted}")

                elif msg_type == "inject_test_speech":
                    # Stream test_speech.pcm directly to pipeline as simulated user speech
                    logger.info("Injecting test speech audio into pipeline...")
                    async def stream_sample():
                        nonlocal is_injecting_test
                        is_injecting_test = True
                        try:
                            # Clear any pre-roll noise from STT buffer so test speech starts cleanly
                            if stt_instance and hasattr(stt_instance, "_audio_buffer"):
                                stt_instance._audio_buffer.clear()
                            with open("test_speech.pcm", "rb") as f:
                                test_pcm = f.read()
                            chunk_size = 2048
                            for i in range(0, len(test_pcm), chunk_size):
                                chunk = test_pcm[i : i + chunk_size]
                                await transport.input().push_browser_audio(chunk)
                                await asyncio.sleep(0.064)
                            # Follow with brief silence to trigger clean VAD turn end
                            silence = b"\x00" * 2048
                            for _ in range(16):
                                await transport.input().push_browser_audio(silence)
                                await asyncio.sleep(0.064)
                        except Exception as e:
                            logger.error(f"Error injecting test speech: {e}")
                        finally:
                            is_injecting_test = False
                    asyncio.create_task(stream_sample())

                elif msg_type == "set_voice":
                    # Dynamic voice change
                    new_voice = data.get("voice", "")
                    if new_voice:
                        if _config.tts_engine == "cartesia":
                            _config.cartesia_voice = new_voice
                        else:
                            _config.qwen_voice = new_voice

                        if tts_instance:
                            try:
                                if hasattr(tts_instance, "set_voice"):
                                    await tts_instance.set_voice(new_voice)
                                elif hasattr(tts_instance, "_settings"):
                                    tts_instance._settings.voice = new_voice
                                logger.info(f"Switched pipeline voice to '{new_voice}'")
                            except Exception as e:
                                logger.error(f"Error setting TTS voice: {e}")
                        elif session_tts:
                            try:
                                if hasattr(session_tts, "set_voice"):
                                    await session_tts.set_voice(new_voice)
                                elif hasattr(session_tts, "_settings"):
                                    session_tts._settings.voice = new_voice
                                logger.info(f"Switched session voice to '{new_voice}'")
                            except Exception as e:
                                logger.error(f"Error setting session TTS voice: {e}")
                        await websocket.send_text(
                            json.dumps({"type": "voice_updated", "voice": new_voice})
                        )

    except WebSocketDisconnect:
        logger.info("Browser client disconnected.")
    except Exception as e:
        logger.error(f"WebSocket session error: {e}")
    finally:
        connection_monitor.cancel()
        try:
            await connection_monitor
        except asyncio.CancelledError:
            pass
        logger.info("Cleaning up pipeline worker session...")
        try:
            await worker.cancel()
            await worker_task
        except Exception:
            pass

        if llm_instance and hasattr(llm_instance, "end_session"):
            await llm_instance.end_session()
        context.set_messages([])


def start_server(host: str = "0.0.0.0", port: int = 7860):
    """Run the Uvicorn web server."""
    import uvicorn
    logger.info(f"Serving web UI at http://localhost:{port} ...")
    uvicorn.run("src.web.server:app", host=host, port=port, reload=False, log_level="info")


if __name__ == "__main__":
    start_server()
