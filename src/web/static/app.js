/**
 * Real-Time Voice Assistant Client
 * WhisperKit STT + OpenRouter LLM + Qwen3-TTS + Pipecat
 * 
 * Features:
 * - Real-time speech transcription directly into the chat conversation (NOT the text input box)
 * - Live interim transcription as the user speaks with animated status
 * - Instant client and server-side interruption (barge-in) when user starts speaking
 * - Separate manual text box for optional typing without voice interference
 * - Light and Dark theme switching with localStorage persistence
 * - Real 16kHz microphone stream downsampled to 16-bit PCM mono
 * - Real 24kHz Web Audio playback with seamless buffer scheduling
 * - Live audio visualizers (mini mic bars & large oscilloscope)
 */

class VoiceAssistantApp {
  constructor() {
    this.ws = null;
    this.audioContext = null;
    this.playbackContext = null;
    this.micStream = null;
    this.audioInputNode = null;
    this.micAnalyser = null;
    this.playbackAnalyser = null;

    this.isMuted = true;
    this.isSpeaking = false;
    this.isUserSpeaking = false;
    this.currentTheme = "dark";

    // Audio playback scheduling queue
    this.playbackQueue = [];
    this.nextPlaybackTime = 0;
    this.activeSourceNodes = [];

    // DOM Elements
    this.statusIndicator = document.getElementById("statusIndicator");
    this.statusText = document.getElementById("statusText");
    this.themeToggleBtn = document.getElementById("themeToggleBtn");
    this.themeIconSun = document.getElementById("themeIconSun");
    this.themeIconMoon = document.getElementById("themeIconMoon");
    this.closeDemoBtn = document.getElementById("closeDemoBtn");

    this.conversationScroll = document.getElementById("conversationScroll");
    this.messagesList = document.getElementById("messagesList");
    this.typingIndicator = document.getElementById("typingIndicator");
    this.typingText = document.getElementById("typingText");
    this.initialTime = document.getElementById("initialTime");

    this.messageInput = document.getElementById("base-ui-_r_o_");
    this.sendBtn = document.getElementById("sendBtn");
    this.micToggleBtn = document.getElementById("micToggleBtn");
    this.micBarsCanvas = document.getElementById("micBarsCanvas");
    this.waveformCanvas = document.getElementById("waveformCanvas");
    this.interruptBtn = document.getElementById("interruptBtn");
    this.audioOptionsBtn = document.getElementById("audioOptionsBtn");
    this.audioMenuPopover = document.getElementById("audioMenuPopover");

    // Right panel sub-tabs & views
    this.subTabOrb = document.getElementById("subTabOrb");
    this.subTabSpecs = document.getElementById("subTabSpecs");
    this.subTabSettings = document.getElementById("subTabSettings");
    this.viewOrb = document.getElementById("viewOrb");
    this.viewSpecs = document.getElementById("viewSpecs");
    this.viewSettings = document.getElementById("viewSettings");

    // Voice Orb canvas & state elements
    this.voiceOrbCanvas = document.getElementById("voiceOrbCanvas");
    this.orbStateBadge = document.getElementById("orbStateBadge");
    this.orbStateText = document.getElementById("orbStateText");

    // Mobile tabs
    this.tabConversation = document.getElementById("tabConversation");
    this.tabCode = document.getElementById("tabCode");
    this.panelConversation = document.getElementById("panelConversation");
    this.panelCode = document.getElementById("panelCode");

    // Settings elements
    this.settingsVoiceSelect = document.getElementById("settingsVoiceSelect");
    this.popoverVoiceSelect = document.getElementById("popoverVoiceSelect");
    this.saveAllSettingsBtn = document.getElementById("saveAllSettingsBtn");
    this.popoverInterruptBtn = document.getElementById("popoverInterruptBtn");

    // Microphone Activation Banner & Bottom Bar Live Input Meter
    this.micActivationBanner = document.getElementById("micActivationBanner");
    this.bannerActivateMicBtn = document.getElementById("bannerActivateMicBtn");
    this.micInputMeterGroup = document.getElementById("micInputMeterGroup");
    this.micRecBadge = document.getElementById("micRecBadge");
    this.micLiveDot = document.getElementById("micLiveDot");
    this.micMeterLabel = document.getElementById("micMeterLabel");
    this.micMeterBarFill = document.getElementById("micMeterBarFill");
    this.micMeterPct = document.getElementById("micMeterPct");

    // Right Panel Mic Monitor Card
    this.micMonitorCard = document.getElementById("micMonitorCard");
    this.micStreamBadge = document.getElementById("micStreamBadge");
    this.micStreamStatusText = document.getElementById("micStreamStatusText");
    this.orbMicMonitorCanvas = document.getElementById("orbMicMonitorCanvas");
    this.orbGaugeFill = document.getElementById("orbGaugeFill");
    this.orbGaugePct = document.getElementById("orbGaugePct");
    this.orbDeviceName = document.getElementById("orbDeviceName");
    this.orbVoiceDetection = document.getElementById("orbVoiceDetection");
    this.orbGainDisplay = document.getElementById("orbGainDisplay");

    // Microphone Device & Digital Gain Controls
    this.settingsMicDeviceSelect = document.getElementById("settingsMicDeviceSelect");
    this.popoverMicDeviceSelect = document.getElementById("popoverMicDeviceSelect");
    this.settingsMicGainSlider = document.getElementById("settingsMicGainSlider");
    this.settingsMicGainValue = document.getElementById("settingsMicGainValue");
    this.popoverMicGainSlider = document.getElementById("popoverMicGainSlider");
    this.popoverMicGainValue = document.getElementById("popoverMicGainValue");

    // Microphone Gain & Level Tracking (1.0x natural unclipped level)
    this.currentMicGain = 1.0;
    this.micGainNode = null;
    this.smoothedMicLevel = 0.0;
    this.selectedAudioDeviceId = localStorage.getItem("pipecat_mic_device") || "";

    // Live speech, reasoning, and karaoke word synchronization
    this.currentLiveUserTextElement = null;
    this.currentAssistantMessageWrapper = null;
    this.currentAssistantMessageContent = null;
    this.currentAssistantTimestamp = null;
    this.currentReasoningDetails = null;
    this.currentReasoningContent = null;
    this.currentReasoningSummary = null;
    this.reasoningStartTime = null;

    // Word-by-word synchronized karaoke tracking
    this.karaokeWords = [];
    this.pendingWordChunks = [];
    this.currentTurnRawText = "";
    this.renderedWordCount = 0;
    this.lastMicRms = 0;
    this.speechStartTime = null;
    this.cartesiaWordIndex = 0;
    this.pipelineTitle = document.getElementById("pipelineTitle");

    this.init();
  }

  async init() {
    this.initTheme();
    this.initTimestamp();
    this.setupEventListeners();
    await this.fetchConfig();
    this.connectWebSocket();
    this.populateAudioDevices();
    this.initVisualizers();
    this.initVoiceOrb();
  }

  /* -------------------------------------------------------------------------- */
  /* Theme Management (Light / Dark)                                            */
  /* -------------------------------------------------------------------------- */
  initTheme() {
    const savedTheme = localStorage.getItem("pipecat_theme");
    // Default to clean minimalist light theme matching requested design
    this.currentTheme = savedTheme || "light";
    this.applyTheme(this.currentTheme);
  }

  applyTheme(theme) {
    this.currentTheme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    document.body.setAttribute("data-theme", theme);
    localStorage.setItem("pipecat_theme", theme);

    if (theme === "light") {
      this.themeIconSun.classList.add("hidden");
      this.themeIconMoon.classList.remove("hidden");
    } else {
      this.themeIconSun.classList.remove("hidden");
      this.themeIconMoon.classList.add("hidden");
    }
  }

  toggleTheme() {
    const nextTheme = this.currentTheme === "dark" ? "light" : "dark";
    this.applyTheme(nextTheme);
  }

  initTimestamp() {
    if (this.initialTime) {
      this.initialTime.textContent = new Date().toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        second: "2-digit",
      });
    }
  }

  /* -------------------------------------------------------------------------- */
  /* Server Configuration & Voices                                              */
  /* -------------------------------------------------------------------------- */
  async fetchConfig() {
    try {
      const res = await fetch("/api/config");
      const config = await res.json();
      this.updateVoiceOptions(config.supported_voices, config.current_voice);
      this.updateSttReadiness(config.stt_ready);

      if (this.pipelineTitle && config.pipeline) {
        this.pipelineTitle.textContent = config.pipeline + (config.stt_ready === false ? " · Voice warming" : "");
        document.title = "Pulse";
      }
      clearTimeout(this.sttReadinessTimer);
      if (config.stt_ready === false) {
        this.sttReadinessTimer = setTimeout(() => this.fetchConfig(), 2000);
      }
    } catch (e) {
      console.warn("Could not load /api/config:", e);
      if (this.sttReady === false) {
        clearTimeout(this.sttReadinessTimer);
        this.sttReadinessTimer = setTimeout(() => this.fetchConfig(), 2000);
      }
    }
  }

  updateSttReadiness(ready) {
    if (ready === false && this.sttReady !== false) {
      this.appendMessage("system", "Voice input is getting ready. You can type meanwhile.");
    } else if (ready === true && this.sttReady === false) {
      this.appendMessage("system", "Voice input is ready.");
    }
    this.sttReady = ready;
  }

  updateVoiceOptions(voices, currentVoice) {
    if (!voices) return;
    const optionsHtml = voices
      .map(
        (v) =>
          `<option value="${v.id}" ${v.id === currentVoice ? "selected" : ""}>
            ${v.name} (${v.desc})
          </option>`
      )
      .join("");

    if (this.settingsVoiceSelect) this.settingsVoiceSelect.innerHTML = optionsHtml;
    if (this.popoverVoiceSelect) this.popoverVoiceSelect.innerHTML = optionsHtml;
  }

  async changeVoice(voiceId) {
    if (!voiceId) return;
    console.log("Switching voice to:", voiceId);

    if (this.settingsVoiceSelect) this.settingsVoiceSelect.value = voiceId;
    if (this.popoverVoiceSelect) this.popoverVoiceSelect.value = voiceId;

    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "set_voice", voice: voiceId }));
    }

    try {
      await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cartesia_voice: voiceId, qwen_voice: voiceId, voice: voiceId }),
      });
    } catch (e) {
      console.warn("Could not save voice change:", e);
    }
  }

  /* -------------------------------------------------------------------------- */
  /* WebSocket Connection & Real-Time Protocol                                  */
  /* -------------------------------------------------------------------------- */
  connectWebSocket() {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const wsUrl = `${protocol}//${window.location.host}/ws`;

    this.updateStatus("connecting", "Connecting...");
    this.ws = new WebSocket(wsUrl);
    this.ws.binaryType = "arraybuffer";

    this.ws.onopen = () => {
      console.log("WebSocket connected to Pipecat voice pipeline.");
      this.fetchConfig();
      this.liveUtterances = new Map();
      this.currentLiveUtteranceId = null;
      this.currentLiveUserTextElement = null;
      this.setMuteState(true);
      this.updateStatus("active", "Assistant Ready");
      this.startMicrophone();
    };

    this.ws.onclose = () => {
      console.log("WebSocket closed. Reconnecting in 2s...");
      if (this.awaitingResponse) {
        this.appendMessage("system", "The connection interrupted your reply. Reconnecting; please send your message again.");
      }
      this.finishResponseWait();
      this.showTyping(false);
      this.setStopButtonActive(false);
      this.updateStatus("idle", "Disconnected");
      setTimeout(() => this.connectWebSocket(), 2000);
    };

    this.ws.onerror = (err) => {
      this.showTyping(false);
      console.error("WebSocket error:", err);
    };

    this.ws.onmessage = (event) => {
      if (typeof event.data === "string") {
        try {
          const data = JSON.parse(event.data);
          this.handleJsonMessage(data);
        } catch (e) {
          console.error("Failed to parse message:", event.data);
        }
      } else if (event.data instanceof ArrayBuffer) {
        // Real-time 24,000 Hz 16-bit PCM chunk from Qwen3-TTS
        this.playAudioChunk(event.data);
      }
    };
  }

  handleJsonMessage(data) {
    switch (data.type) {
      case "response_start":
        this.responseFailed = false;
        this.beginResponseWait();
        this.showTyping(true, "Thinking...");
        this.updateStatus("thinking", "Thinking...");
        break;

      case "response_end":
        if (data.failed) this.responseFailed = true;
        if (this.awaitingResponse && !this.responseHasText && !this.responseFailed) {
          this.handleJsonMessage({type: "error", code: "model_request_failed", error: "The model finished without a reply. Please try again."});
        }
        this.finishResponseWait();
        this.showTyping(false);
        if (!this.responseFailed && !this.isSpeaking) {
          this.updateStatus("active", "Assistant Ready");
        }
        break;

      case "user_started_speaking":
        this.isUserSpeaking = true;
        this.updateLiveUserInterim("", data.utterance_id);
        if (!this.isSpeaking) {
          this.updateStatus("listening", "Listening...");
        }
        break;

      case "interim_transcription":
        // Live speech-to-text words from WhisperKit while talking!
        if (data.text && data.text.trim()) {
          if (this.isSpeaking) {
            // Only interrupt if genuine spoken words are recognized
            this.triggerInterruption();
          }
          this.updateLiveUserInterim(data.text, data.utterance_id);
        }
        break;

      case "user_transcription":
        // Finalized transcription of user utterance
        if (data.text && data.text.trim()) {
          if (this.isSpeaking) {
            this.triggerInterruption();
          }
          this.finalizeUserSpeech(data.text, data.utterance_id);
          this.resetAssistantTurn();
          this.beginResponseWait();
          this.showTyping(true, "Thinking...");
        } else {
          this.finalizeUserSpeech("", data.utterance_id);
          if (!this.isSpeaking) {
            this.updateStatus("active", "Assistant Ready");
          }
        }
        break;

      case "user_stopped_speaking":
        this.isUserSpeaking = false;
        if (this.currentLiveUserTextElement && this.currentLiveUserTextElement.textContent.trim()) {
          this.updateStatus("transcribing", "Transcribing...");
          this.showTyping(true, "Transcribing...");
        } else {
          this.discardEmptyLiveUserSpeech();
          if (!this.isSpeaking) {
            this.updateStatus("active", "Assistant Ready");
          }
        }
        break;

      case "interrupted":
        // Pipeline emitted InterruptionFrame
        this.finishResponseWait();
        this.stopAllPlayback();
        break;

      case "bot_reasoning_start":
      case "bot_reasoning_chunk":
      case "bot_reasoning_end":
        // Drop model scratchpad/thought frames so internal reasoning is never rendered in chat bubble
        break;

      case "bot_text_chunk":
        // Streaming tokens from OpenRouter LLM
        this.responseHasText = true;
        this.showTyping(false);
        this.streamAssistantToken(data.text);
        break;

      case "tts_words":
        // Real-time word alignment for karaoke synchronization (Qwen)
        this.handleTtsWords(data);
        break;

      case "tts_word":
        // Real-time word timestamp emitted by Cartesia Sonic
        this.handleCartesiaWord(data);
        break;

      case "tts_started":
        this._playbackSuppressedUntilNextTurn = false;
        this.showTyping(false);
        this.updateStatus("speaking", "Assistant Speaking");
        this.setStopButtonActive(true);
        break;

      case "tts_stopped":
        if (this.activeSourceNodes.length === 0) {
          this.finalizeKaraokeTurn();
          this.updateStatus("active", "Assistant Ready");
          this.setStopButtonActive(false);
        }
        break;

      case "status":
        if (data.speaking !== undefined) {
          if (data.speaking) {
            this.isSpeaking = true;
            this.setStopButtonActive(true);
            this.updateStatus("speaking", "Assistant Speaking");
            this.showTyping(false);
          } else {
            if (this.activeSourceNodes.length === 0) {
              this.isSpeaking = false;
              this.setStopButtonActive(false);
              this.updateStatus("active", "Assistant Ready");
            }
          }
        }
        if (data.user_speaking !== undefined) {
          this.isUserSpeaking = data.user_speaking;
          if (data.user_speaking) {
            this.updateStatus("listening", "Listening...");
          }
        }
        if (data.state === "thinking") {
          this.updateStatus("thinking", "Thinking...");
          this.showTyping(true, "Thinking...");
        }
        break;

      case "voice_updated":
        console.log("Voice updated to:", data.voice);
        if (data.voice) {
          if (this.settingsVoiceSelect) this.settingsVoiceSelect.value = data.voice;
          if (this.popoverVoiceSelect) this.popoverVoiceSelect.value = data.voice;
        }
        break;

      case "error":
        this.responseFailed = true;
        this.finishResponseWait();
        this.showTyping(false);
        this.updateStatus("error", "Reply unavailable");
        this.setStopButtonActive(false);
        const modelErrors = new Set(["free_daily_quota", "model_rate_limit", "model_authentication",
          "model_unavailable", "model_request_failed", "model_timeout", "response_language", "stt_timeout", "stt_failed"]);
        this.appendMessage("system", modelErrors.has(data.code) ? data.error : "The voice service could not complete the reply. Please try again.");
        break;
    }
  }

  beginResponseWait() {
    this.finishResponseWait();
    this.awaitingResponse = true;
    this.responseHasText = false;
    this.responseTimer = setTimeout(() => {
      if (this.awaitingResponse) {
        this.handleJsonMessage({type: "error", code: "model_timeout", error: "The reply did not arrive. Please try again."});
      }
    }, 22000);
  }

  finishResponseWait() {
    clearTimeout(this.responseTimer);
    this.responseTimer = null;
    this.awaitingResponse = false;
  }

  /* -------------------------------------------------------------------------- */
  /* -------------------------------------------------------------------------- */
  /* Real-Time Microphone Ingestion & Universal 16kHz Downsampling              */
  /* -------------------------------------------------------------------------- */
  downsampleTo16000(buffer, inSampleRate) {
    if (inSampleRate === 16000) return buffer;
    if (inSampleRate === 48000) {
      // High-fidelity 3:1 integer decimation with 3-tap anti-aliasing average
      const outLength = Math.floor(buffer.length / 3);
      const out = new Float32Array(outLength);
      for (let i = 0; i < outLength; i++) {
        const idx = i * 3;
        out[i] = (buffer[idx] + buffer[idx + 1] + buffer[idx + 2]) / 3.0;
      }
      return out;
    }
    const ratio = inSampleRate / 16000;
    const outLength = Math.floor(buffer.length / ratio);
    const result = new Float32Array(outLength);
    for (let i = 0; i < outLength; i++) {
      const originIdx = i * ratio;
      const idx0 = Math.floor(originIdx);
      const idx1 = Math.min(idx0 + 1, buffer.length - 1);
      const frac = originIdx - idx0;
      result[i] = buffer[idx0] * (1 - frac) + buffer[idx1] * frac;
    }
    return result;
  }

  /* -------------------------------------------------------------------------- */
  /* Real-Time Microphone Ingestion & Audio Hardware Management                 */
  /* -------------------------------------------------------------------------- */
  async populateAudioDevices() {
    try {
      if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
      const devices = await navigator.mediaDevices.enumerateDevices();
      const audioInputs = devices.filter((d) => d.kind === "audioinput");
      if (audioInputs.length === 0) return;

      const html = audioInputs
        .map((d, idx) => {
          const label = d.label || `Microphone ${idx + 1}`;
          const isSel = (this.selectedAudioDeviceId && d.deviceId === this.selectedAudioDeviceId) ? "selected" : "";
          return `<option value="${d.deviceId}" ${isSel}>${label}</option>`;
        })
        .join("");

      if (this.settingsMicDeviceSelect) this.settingsMicDeviceSelect.innerHTML = html;
      if (this.popoverMicDeviceSelect) this.popoverMicDeviceSelect.innerHTML = html;
    } catch (e) {
      console.warn("Could not enumerate audio devices:", e);
    }
  }

  setMicGain(value) {
    const num = parseFloat(value) || 1.0;
    this.currentMicGain = Math.max(0.5, Math.min(5.0, num));
    if (this.micGainNode) {
      this.micGainNode.gain.value = this.currentMicGain;
    }
    const label = `${this.currentMicGain.toFixed(1)}x`;
    if (this.settingsMicGainValue) this.settingsMicGainValue.textContent = `${label}`;
    if (this.popoverMicGainValue) this.popoverMicGainValue.textContent = label;
    if (this.orbGainDisplay) this.orbGainDisplay.textContent = `${label} Gain`;
    if (this.settingsMicGainSlider) this.settingsMicGainSlider.value = this.currentMicGain;
    if (this.popoverMicGainSlider) this.popoverMicGainSlider.value = this.currentMicGain;
  }

  async switchMicrophoneDevice(deviceId) {
    console.log("Switching microphone device to:", deviceId);
    this.selectedAudioDeviceId = deviceId;
    localStorage.setItem("pipecat_mic_device", deviceId);
    if (this.settingsMicDeviceSelect) this.settingsMicDeviceSelect.value = deviceId;
    if (this.popoverMicDeviceSelect) this.popoverMicDeviceSelect.value = deviceId;

    if (this.micStream) {
      this.micStream.getTracks().forEach((t) => t.stop());
      this.micStream = null;
    }
    await this.startMicrophone();
  }

  setMuteState(muted) {
    this.isMuted = Boolean(muted);

    // 1. Physically enable/disable tracks in the browser MediaStream
    if (this.micStream) {
      this.micStream.getAudioTracks().forEach((track) => {
        track.enabled = !this.isMuted;
      });
    }

    // 2. Clear any pending PCM buffers so no lingering voice audio transmits
    this._pcmSampleAccumulator = [];

    // 3. Notify backend over WebSocket
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "mic_muted", muted: this.isMuted }));
    }

    // 4. Update button visual state & accessible attributes
    if (this.micToggleBtn) {
      this.micToggleBtn.dataset.state = this.isMuted ? "muted" : "active";
      this.micToggleBtn.classList.toggle("muted", this.isMuted);
      this.micToggleBtn.classList.remove("speaking");
      this.micToggleBtn.setAttribute(
        "aria-label",
        this.isMuted ? "Unmute microphone" : "Mute microphone"
      );
      this.micToggleBtn.setAttribute(
        "title",
        this.isMuted ? "Unmute microphone (Currently Muted)" : "Mute microphone (Currently Active)"
      );
    }

    // 5. Toggle Normal vs Slashed Mic-Off SVG Icon
    const normalIcon = document.getElementById("micIconNormal");
    const mutedIcon = document.getElementById("micIconMuted");
    if (normalIcon && mutedIcon) {
      normalIcon.classList.toggle("hidden", this.isMuted);
      mutedIcon.classList.toggle("hidden", !this.isMuted);
    }

    // 6. Update UI meters and Voice Orb monitor
    if (this.isMuted) {
      this.updateStatus("idle", "Microphone Muted");
      if (this.micMeterLabel) this.micMeterLabel.textContent = "MUTED";
      if (this.micMeterBarFill) this.micMeterBarFill.style.width = "0%";
      if (this.micMeterPct) this.micMeterPct.textContent = "MUTED";
      if (this.micLiveDot) this.micLiveDot.className = "mic-live-dot";
      if (this.micInputMeterGroup) {
        this.micInputMeterGroup.classList.remove("active", "speaking");
        this.micInputMeterGroup.classList.add("muted");
      }
      if (this.orbVoiceDetection) {
        this.orbVoiceDetection.textContent = "Muted";
        this.orbVoiceDetection.className = "monitor-v text-destructive font-semibold";
      }
      if (this.orbGaugeFill) this.orbGaugeFill.style.width = "0%";
      if (this.orbGaugePct) this.orbGaugePct.textContent = "MUTED";
      if (this.micStreamBadge) {
        this.micStreamBadge.dataset.status = "muted";
        if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Muted";
      }
    } else {
      this.updateStatus("active", "Assistant Ready");
      if (this.micMeterLabel) this.micMeterLabel.textContent = "MIC LIVE";
      if (this.micInputMeterGroup) this.micInputMeterGroup.classList.remove("muted");
      if (this.orbVoiceDetection) {
        this.orbVoiceDetection.textContent = "Listening";
        this.orbVoiceDetection.className = "monitor-v text-emerald-600";
      }
      if (this.micStreamBadge) {
        this.micStreamBadge.dataset.status = "active";
        if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Active (16kHz)";
      }
    }
  }

  async toggleMute() {
    if (!this.micStream) {
      await this.startMicrophone();
      this.setMuteState(false);
    } else {
      this.setMuteState(!this.isMuted);
    }
  }

  async unlockAudioContexts() {
    try {
      if (this.audioContext && this.audioContext.state === "suspended") {
        await this.audioContext.resume();
      }
      if (this.playbackContext && this.playbackContext.state === "suspended") {
        await this.playbackContext.resume();
      }
      if (!this.micStream && !this._startingMicrophone) {
        await this.startMicrophone();
      }
      if (this.micActivationBanner) {
        this.micActivationBanner.classList.add("hidden");
      }
    } catch (e) {
      console.warn("Audio unlock error:", e);
    }
  }

  async startMicrophone() {
    if (this._startingMicrophone) return;
    if (this.micStream) {
      if (this.audioContext && this.audioContext.state === "suspended") {
        try { await this.audioContext.resume(); } catch (e) {}
      }
      return;
    }

    this._startingMicrophone = true;
    try {
      // 1. Acquire microphone with browser echo cancellation and noise suppression
      const audioConstraints = {
        channelCount: { ideal: 1 },
        echoCancellation: { ideal: true },
        noiseSuppression: { ideal: true },
        autoGainControl: { ideal: true },
      };
      if (this.selectedAudioDeviceId) {
        audioConstraints.deviceId = { exact: this.selectedAudioDeviceId };
      }

      this.micStream = await navigator.mediaDevices.getUserMedia({
        audio: audioConstraints,
      });

      // Configure tracks according to current mute state
      this.micStream.getAudioTracks().forEach((track) => {
        track.enabled = !this.isMuted;
      });

      const audioTrack = this.micStream.getAudioTracks()[0];
      if (audioTrack && audioTrack.label) {
        console.log(`Active microphone input device: ${audioTrack.label}`);
        if (this.orbDeviceName) {
          this.orbDeviceName.textContent = audioTrack.label;
          this.orbDeviceName.title = audioTrack.label;
        }
      }

      // Re-populate device list now that user granted mic permissions (device labels are visible!)
      this.populateAudioDevices();

      // 2. Create AudioContext with hardware rate to avoid Chrome createMediaStreamSource silence bug
      this.audioContext = new (window.AudioContext || window.webkitAudioContext)();

      // Handle suspended audio context (browser autoplay restrictions)
      const updateAudioContextUi = () => {
        if (!this.audioContext) return;
        const isSuspended = this.audioContext.state === "suspended";
        if (isSuspended) {
          if (this.micActivationBanner) this.micActivationBanner.classList.remove("hidden");
          if (this.micStreamBadge) {
            this.micStreamBadge.dataset.status = "suspended";
            if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Click to Unlock";
          }
          if (this.micMeterLabel) this.micMeterLabel.textContent = "CLICK MIC";
        } else {
          if (this.micActivationBanner) this.micActivationBanner.classList.add("hidden");
          if (this.micStreamBadge) {
            this.micStreamBadge.dataset.status = "active";
            if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Active (16kHz)";
          }
          if (this.micMeterLabel) this.micMeterLabel.textContent = "MIC LIVE";
        }
      };

      this.audioContext.onstatechange = updateAudioContextUi;
      try {
        await this.audioContext.resume();
      } catch (e) {
        console.warn("AudioContext suspended awaiting user gesture:", e);
      }
      updateAudioContextUi();

      const nativeSampleRate = this.audioContext.sampleRate;
      console.log(`Microphone acquired. Hardware audio sample rate: ${nativeSampleRate} Hz`);

      const source = this.audioContext.createMediaStreamSource(this.micStream);

      // Digital pre-gain to ensure voice signals cleanly cross VAD and WhisperKit ASR thresholds
      this.micGainNode = this.audioContext.createGain();
      this.micGainNode.gain.value = this.currentMicGain;
      source.connect(this.micGainNode);

      this.micAnalyser = this.audioContext.createAnalyser();
      this.micAnalyser.fftSize = 128;
      this.micGainNode.connect(this.micAnalyser);

      // Buffer size: 2048 if 16kHz (~128ms), else 4096
      const bufferSize = nativeSampleRate === 16000 ? 2048 : 4096;
      this.audioInputNode = this.audioContext.createScriptProcessor(bufferSize, 1, 1);
      // Retain strong reference on window to prevent GC
      window._activeScriptProcessor = this.audioInputNode;

      let pcmPacketCount = 0;
      this._pcmSampleAccumulator = [];
      this._adaptiveGain = 4.5;

      this.audioInputNode.onaudioprocess = (e) => {
        // Clear output buffer so microphone audio is not routed back to local speakers
        const outputFloat32 = e.outputBuffer.getChannelData(0);
        outputFloat32.fill(0);

        if (this.isMuted || this.sttReady === false || this._isInjectingTest || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;

        const inputFloat32 = e.inputBuffer.getChannelData(0);

        let resampled16k;
        if (nativeSampleRate === 16000) {
          resampled16k = inputFloat32;
        } else {
          resampled16k = this.downsampleTo16000(inputFloat32, nativeSampleRate);
        }

        if (!resampled16k || resampled16k.length === 0) return;

        // Clean uniform 1024-sample chunks (2048 bytes = 64ms of 16kHz audio)
        for (let i = 0; i < resampled16k.length; i++) {
          this._pcmSampleAccumulator.push(resampled16k[i]);
        }

        const CHUNK_SIZE = 1024;
        while (this._pcmSampleAccumulator.length >= CHUNK_SIZE) {
          const slice = this._pcmSampleAccumulator.splice(0, CHUNK_SIZE);
          
          // Calculate chunk RMS for intelligent noise gating
          let sumSquares = 0;
          for (let i = 0; i < CHUNK_SIZE; i++) {
            sumSquares += slice[i] * slice[i];
          }
          const rms = Math.sqrt(sumSquares / CHUNK_SIZE);

          const pcm16 = new Int16Array(CHUNK_SIZE);
          // Noise gate: background hiss / room noise below 0.007 is gated to pure silence
          if (rms < 0.007) {
            pcm16.fill(0);
          } else {
            for (let i = 0; i < CHUNK_SIZE; i++) {
              const s = Math.max(-1.0, Math.min(1.0, slice[i]));
              pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
            }
          }

          // Stream clean 16kHz PCM to WhisperKit STT & Silero VAD over WebSocket
          this.ws.send(pcm16.buffer);
          pcmPacketCount++;
          if (pcmPacketCount % 100 === 1) {
            console.log(`Streaming mic audio: sent ${pcmPacketCount} packets (${pcm16.byteLength} bytes/packet)`);
          }
        }
      };

      this.micGainNode.connect(this.audioInputNode);
      this.audioInputNode.connect(this.audioContext.destination);

      if (!this.isMuted) {
        this.micToggleBtn.dataset.state = "active";
        this.micToggleBtn.setAttribute("aria-label", "Mute microphone");
        this.micToggleBtn.setAttribute("title", "Toggle microphone (Active)");
        this.updateStatus("active", "Assistant Ready");
      } else {
        this.setMuteState(true);
      }
      console.log("Microphone actively configured with Pipecat!");
    } catch (err) {
      console.error("Microphone access error:", err);
      this.micToggleBtn.dataset.state = "inactive";
      this.micToggleBtn.setAttribute("aria-label", "Click to start microphone");
      this.micToggleBtn.setAttribute("title", "Click to start microphone (Voice Input)");
      this.updateStatus("idle", "Click Mic to Enable");
      if (this.micActivationBanner) this.micActivationBanner.classList.remove("hidden");
    } finally {
      this._startingMicrophone = false;
    }
  }

  /* -------------------------------------------------------------------------- */
  /* Real Audio Playback (24kHz Web Audio API)                                  */
  /* -------------------------------------------------------------------------- */
  playAudioChunk(arrayBuffer) {
    if (!this.playbackContext) {
      this.playbackContext = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: 24000
      });
      this.playbackAnalyser = this.playbackContext.createAnalyser();
      this.playbackAnalyser.fftSize = 64;
      this.playbackGain = this.playbackContext.createGain();
      this.playbackGain.gain.value = 1.0;
      this.playbackAnalyser.connect(this.playbackGain);
      this.playbackGain.connect(this.playbackContext.destination);
    }

    if (this.playbackContext.state === "suspended") {
      this.playbackContext.resume().catch((e) => console.warn("playbackContext resume error:", e));
    }

    if (this._playbackSuppressedUntilNextTurn) {
      return; // Discard audio chunks while speech turn is stopped
    }

    const pcm16 = new Int16Array(arrayBuffer);
    if (pcm16.length === 0) return;

    const float32 = new Float32Array(pcm16.length);
    for (let i = 0; i < pcm16.length; i++) {
      float32[i] = pcm16[i] / 32768.0;
    }

    const audioBuffer = this.playbackContext.createBuffer(1, float32.length, 24000);
    audioBuffer.getChannelData(0).set(float32);

    const source = this.playbackContext.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(this.playbackAnalyser);

    const currentTime = this.playbackContext.currentTime;
    if (this.nextPlaybackTime < currentTime) {
      this.nextPlaybackTime = currentTime + 0.03; // 30ms jitter buffer
    }

    const scheduledStartTime = this.nextPlaybackTime;

    if (this.speechStartTime === null) {
      this.speechStartTime = scheduledStartTime;
      // Calibrate all previously received words waiting for speech playback
      for (let i = 0; i < this.karaokeWords.length; i++) {
        const item = this.karaokeWords[i];
        if (typeof item.pts === "number") {
          item.absStart = this.speechStartTime + item.pts;
          item.absEnd = item.absStart + 0.32;
        } else {
          item.absStart = this.speechStartTime + i * 0.28;
          item.absEnd = item.absStart + 0.28;
        }
      }
      for (let i = 0; i < this.karaokeWords.length - 1; i++) {
        if (this.karaokeWords[i].absStart !== null && this.karaokeWords[i + 1].absStart !== null) {
          this.karaokeWords[i].absEnd = this.karaokeWords[i + 1].absStart;
        }
      }
    }

    source.start(scheduledStartTime);
    this.nextPlaybackTime += audioBuffer.duration;

    // Attach pending karaoke word timestamps to absolute Web Audio timeline
    if (this.pendingWordChunks.length > 0) {
      const chunk = this.pendingWordChunks.shift();
      for (const w of chunk.words) {
        this.karaokeWords.push({
          index: w.index,
          word: w.word,
          absStart: scheduledStartTime + w.start,
          absEnd: scheduledStartTime + w.end,
        });
      }
    }

    this.activeSourceNodes.push(source);
    this.isSpeaking = true;
    this.updateStatus("speaking", "Assistant Speaking");
    this.setStopButtonActive(true);

    source.onended = () => {
      const idx = this.activeSourceNodes.indexOf(source);
      if (idx !== -1) this.activeSourceNodes.splice(idx, 1);
      if (this.activeSourceNodes.length === 0) {
        this.isSpeaking = false;
        this.updateStatus("active", "Assistant Ready");
        this.finalizeKaraokeTurn();
        this.speechStartTime = null;
        this.setStopButtonActive(false);
      }
    };
  }

  stopAllPlayback() {
    for (const source of this.activeSourceNodes) {
      try {
        source.stop();
        source.disconnect();
      } catch (e) {}
    }
    this.activeSourceNodes = [];
    if (this.playbackContext) {
      this.nextPlaybackTime = this.playbackContext.currentTime;
    }
    this.isSpeaking = false;
    this.updateStatus("active", "Assistant Ready");
    this.finalizeKaraokeTurn();
    this.speechStartTime = null;
    this.karaokeWords = [];
    this.pendingWordChunks = [];
    this.setStopButtonActive(false);
  }

  /* -------------------------------------------------------------------------- */
  /* Real-Time Live Speech Transcription & Chat Rendering                       */
  /* -------------------------------------------------------------------------- */

  // 1. Create a live speech bubble in the chat the moment user begins talking
  startLiveUserSpeech() {
    if (this.currentLiveUserTextElement) return;

    const item = document.createElement("div");
    item.className = "flex flex-col gap-2 message-item user active-live-speech";

    const roleLabel = document.createElement("div");
    roleLabel.className = "message-role-label text-user-foreground";
    roleLabel.setAttribute("data-slot", "message-role");
    roleLabel.textContent = "user";

    const contentWrapper = document.createElement("div");
    contentWrapper.className = "message-content-wrapper";
    contentWrapper.setAttribute("data-slot", "message-content");

    const messageText = document.createElement("div");
    messageText.className = "inline-block message-text live-speech-text";
    messageText.textContent = "Listening to your voice...";

    const time = document.createElement("div");
    time.className = "message-timestamp";
    time.textContent = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });

    contentWrapper.appendChild(messageText);
    contentWrapper.appendChild(time);
    item.appendChild(roleLabel);
    item.appendChild(contentWrapper);

    this.messagesList.appendChild(item);
    this.currentLiveUserTextElement = messageText;
    this.scrollToBottom();
  }

  // 2. Update the live speech bubble in real-time as WhisperKit STT transcribes words
  updateLiveUserInterim(text, utteranceId) {
    this.liveUtterances ||= new Map();
    if (utteranceId != null && utteranceId !== this.currentLiveUtteranceId) {
      // A final for the previous pause may still be decoding while a new turn starts.
      this.currentLiveUserTextElement = this.liveUtterances.get(utteranceId) || null;
      this.currentLiveUtteranceId = utteranceId;
    }
    if (!this.currentLiveUserTextElement) {
      this.startLiveUserSpeech();
    }
    if (utteranceId != null) this.liveUtterances.set(utteranceId, this.currentLiveUserTextElement);
    if (this.currentLiveUserTextElement && text) {
      // Each new audio snapshot decodes from its first token again. Keep the
      // previous preview visible until that pass catches up, avoiding flicker.
      const previous = this.currentLiveUserTextElement.textContent;
      if (previous.length > text.length && previous.startsWith(text)) return;
      this.currentLiveUserTextElement.textContent = text;
      this.scrollToBottom();
    }
  }

  // 3. Finalize the user bubble once speech turn ends
  finalizeUserSpeech(text, utteranceId) {
    const currentElement = this.currentLiveUserTextElement;
    const currentId = this.currentLiveUtteranceId;
    const anotherTurnIsLive = utteranceId != null && currentId != null && utteranceId !== currentId;
    if (utteranceId != null) {
      this.currentLiveUserTextElement = this.liveUtterances?.get(utteranceId) || null;
      this.liveUtterances?.delete(utteranceId);
    }
    if (this.currentLiveUserTextElement) {
      if (!text) {
        this.currentLiveUserTextElement.closest(".message-item")?.remove();
        this.currentLiveUserTextElement = null;
      }
    }
    if (this.currentLiveUserTextElement) {
      if (text) {
        this.currentLiveUserTextElement.textContent = text;
      }
      this.currentLiveUserTextElement.classList.remove("live-speech-text");
      const parent = this.currentLiveUserTextElement.closest(".active-live-speech");
      if (parent) parent.classList.remove("active-live-speech");
      this.currentLiveUserTextElement = null;
    } else if (text) {
      this.appendMessage("user", text);
    }
    if (anotherTurnIsLive) {
      this.currentLiveUserTextElement = currentElement;
      this.currentLiveUtteranceId = currentId;
    } else {
      this.currentLiveUtteranceId = null;
    }
    this.scrollToBottom();
  }

  // 4. Discard live user bubble if no actual words were recognized (e.g. ambient noise / click)
  discardEmptyLiveUserSpeech() {
    if (this.currentLiveUserTextElement) {
      const text = this.currentLiveUserTextElement.textContent.trim();
      if (!text || text === "Listening to your voice...") {
        const item = this.currentLiveUserTextElement.closest(".message-item");
        if (item && item.parentNode) {
          item.parentNode.removeChild(item);
        }
      }
      this.currentLiveUserTextElement = null;
    }
  }

  // Reset tracking state for assistant output
  resetAssistantTurn() {
    this.currentAssistantMessageWrapper = null;
    this.currentAssistantMessageContent = null;
    this.currentAssistantTimestamp = null;
    this.currentReasoningDetails = null;
    this.currentReasoningContent = null;
    this.currentReasoningSummary = null;
    this.reasoningStartTime = null;
    this.karaokeWords = [];
    this.pendingWordChunks = [];
    this.currentTurnRawText = "";
    this.renderedWordCount = 0;
    this.speechStartTime = null;
    this.cartesiaWordIndex = 0;
  }

  // Create an assistant turn bubble with slot for reasoning + spoken content
  createAssistantTurn() {
    const item = document.createElement("div");
    item.className = "flex flex-col gap-2 message-item assistant";

    const roleLabel = document.createElement("div");
    roleLabel.className = "message-role-label text-agent-foreground";
    roleLabel.setAttribute("data-slot", "message-role");
    roleLabel.textContent = "assistant";

    const contentWrapper = document.createElement("div");
    contentWrapper.className = "message-content-wrapper";
    contentWrapper.setAttribute("data-slot", "message-content");

    const time = document.createElement("div");
    time.className = "message-timestamp";
    time.textContent = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });

    contentWrapper.appendChild(time);
    item.appendChild(roleLabel);
    item.appendChild(contentWrapper);

    this.messagesList.appendChild(item);

    this.currentAssistantMessageWrapper = contentWrapper;
    this.currentAssistantTimestamp = time;
    this.currentAssistantMessageContent = null;
    this.currentReasoningDetails = null;
    this.currentReasoningContent = null;
    this.currentReasoningSummary = null;
  }

  // Append a static message (for manual typing or assistant responses)
  appendMessage(role, text) {
    const isAssistant = role === "assistant";

    const item = document.createElement("div");
    item.className = `flex flex-col gap-2 message-item ${role}`;

    const roleLabel = document.createElement("div");
    roleLabel.className = `message-role-label ${isAssistant ? "text-agent-foreground" : "text-user-foreground"}`;
    roleLabel.setAttribute("data-slot", "message-role");
    roleLabel.textContent = role === "system" ? "system" : isAssistant ? "assistant" : "user";

    const contentWrapper = document.createElement("div");
    contentWrapper.className = "message-content-wrapper";
    contentWrapper.setAttribute("data-slot", "message-content");

    const messageText = document.createElement("div");
    messageText.className = "inline-block message-text";
    messageText.textContent = text;

    const time = document.createElement("div");
    time.className = "message-timestamp";
    time.textContent = new Date().toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    });

    contentWrapper.appendChild(messageText);
    contentWrapper.appendChild(time);
    item.appendChild(roleLabel);
    item.appendChild(contentWrapper);

    this.messagesList.appendChild(item);
    this.scrollToBottom();

    if (isAssistant) {
      this.currentAssistantMessageWrapper = contentWrapper;
      this.currentAssistantMessageContent = messageText;
      this.currentAssistantTimestamp = time;
    }
  }

  // 4. Reasoning / Thinking UI (Disabled to prevent internal scratchpad monologues from leaking)
  startAssistantReasoning() {}
  streamAssistantReasoning(chunk) {}
  finishAssistantReasoning() {}

  /* -------------------------------------------------------------------------- */
  /* Synchronized Word-by-Word Karaoke Engine                                   */
  /* -------------------------------------------------------------------------- */
  handleTtsWords(data) {
    if (!data || !data.words || data.words.length === 0) return;
    this.pendingWordChunks.push(data);
    this.ensureWordsInBubble(data.words);
  }

  handleCartesiaWord(data) {
    if (!data || !data.word) return;
    const word = data.word.trim();
    if (!word) return;
    const wordIdx = this.cartesiaWordIndex++;

    if (!this.currentAssistantMessageContent) {
      if (!this.currentAssistantMessageWrapper) {
        this.createAssistantTurn();
      }
      const messageText = document.createElement("div");
      messageText.className = "inline-block message-text";
      this.currentAssistantMessageWrapper.insertBefore(messageText, this.currentAssistantTimestamp);
      this.currentAssistantMessageContent = messageText;
    }

    let span = this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${wordIdx}"]`);
    if (!span) {
      span = document.createElement("span");
      span.className = "karaoke-word karaoke-pending";
      span.setAttribute("data-word-idx", wordIdx);
      span.textContent = word + " ";
      this.currentAssistantMessageContent.appendChild(span);
      this.renderedWordCount = Math.max(this.renderedWordCount, wordIdx + 1);
    }

    const pts = typeof data.pts === "number" ? data.pts : null;
    const prev = this.karaokeWords.length > 0 ? this.karaokeWords[this.karaokeWords.length - 1] : null;

    let absStart = null;
    if (this.speechStartTime !== null) {
      absStart = pts !== null ? this.speechStartTime + pts : (prev && prev.absEnd ? prev.absEnd : this.speechStartTime + wordIdx * 0.28);
    }

    const item = {
      index: wordIdx,
      word: span ? span.textContent.trim() : word,
      pts: pts,
      absStart: absStart,
      absEnd: absStart !== null ? absStart + 0.32 : null,
      element: span,
    };

    if (prev && prev.absEnd && item.absStart !== null && prev.absEnd > item.absStart) {
      prev.absEnd = item.absStart;
    }

    this.karaokeWords.push(item);
    this.scrollToBottom();
  }

  ensureWordsInBubble(words) {
    if (!this.currentAssistantMessageContent) {
      if (!this.currentAssistantMessageWrapper) {
        this.createAssistantTurn();
      }
      const messageText = document.createElement("div");
      messageText.className = "inline-block message-text";
      this.currentAssistantMessageWrapper.insertBefore(messageText, this.currentAssistantTimestamp);
      this.currentAssistantMessageContent = messageText;
    }

    for (const w of words) {
      let span = this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${w.index}"]`);
      if (!span) {
        span = document.createElement("span");
        span.className = "karaoke-word karaoke-pending";
        span.setAttribute("data-word-idx", w.index);
        span.textContent = w.word + " ";
        this.currentAssistantMessageContent.appendChild(span);
        this.renderedWordCount = Math.max(this.renderedWordCount, w.index + 1);
      }
    }
    this.scrollToBottom();
  }

  ensureKaraokeWordSpans() {
    if (!this.currentAssistantMessageContent) return;
    const spans = this.currentAssistantMessageContent.querySelectorAll(".karaoke-word");
    if (spans.length > 0 && this.karaokeWords.length === 0) {
      const startTime = this.speechStartTime || (this.playbackContext ? this.playbackContext.currentTime : 0);
      spans.forEach((span, idx) => {
        this.karaokeWords.push({
          index: idx,
          word: span.textContent.trim(),
          pts: idx * 0.28,
          absStart: startTime + idx * 0.28,
          absEnd: startTime + (idx + 1) * 0.28,
          element: span,
        });
      });
    }
  }

  updateKaraokeHighlights() {
    if (!this.currentAssistantMessageContent) return;

    if (this.karaokeWords.length === 0 && this.isSpeaking) {
      this.ensureKaraokeWordSpans();
    }
    if (this.karaokeWords.length === 0) return;

    const now = this.playbackContext ? this.playbackContext.currentTime : 0;

    // When speech has ended, ensure all words finalize to crisp readable text
    if (!this.isSpeaking && this.activeSourceNodes.length === 0) {
      this.finalizeKaraokeTurn();
      return;
    }

    for (let i = 0; i < this.karaokeWords.length; i++) {
      const item = this.karaokeWords[i];
      if (!item.element) {
        item.element = this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${item.index}"]`);
      }
      const el = item.element;
      if (!el) continue;

      if (item.absStart === null) {
        const base = this.speechStartTime || now;
        item.absStart = base + i * 0.28;
        item.absEnd = item.absStart + 0.28;
      }

      if (now < item.absStart) {
        if (!el.classList.contains("karaoke-pending")) {
          el.className = "karaoke-word karaoke-pending";
        }
      } else if (now >= item.absStart && (item.absEnd === null || now < item.absEnd)) {
        if (!el.classList.contains("karaoke-active")) {
          el.className = "karaoke-word karaoke-active";
        }
      } else {
        if (!el.classList.contains("karaoke-spoken")) {
          el.className = "karaoke-word karaoke-spoken";
        }
      }
    }
  }

  finalizeKaraokeTurn() {
    if (this.karaokeWords.length > 0) {
      for (const item of this.karaokeWords) {
        const el = item.element || (this.currentAssistantMessageContent ? this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${item.index}"]`) : null);
        if (el) el.className = "karaoke-word karaoke-spoken";
      }
    }
    if (this.currentAssistantMessageContent) {
      const pendingSpans = this.currentAssistantMessageContent.querySelectorAll(
        ".karaoke-word.karaoke-pending, .karaoke-word.karaoke-active"
      );
      pendingSpans.forEach((el) => (el.className = "karaoke-word karaoke-spoken"));

      // Guarantee full punctuated text from LLM tokens is retained in the bubble
      if (this.currentTurnRawText && this.currentTurnRawText.trim()) {
        const words = this.currentTurnRawText.trim().split(/\s+/).filter(Boolean);
        for (let i = 0; i < words.length; i++) {
          let span = this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${i}"]`);
          if (!span) {
            span = document.createElement("span");
            span.className = "karaoke-word karaoke-spoken";
            span.setAttribute("data-word-idx", i);
            span.textContent = words[i] + " ";
            this.currentAssistantMessageContent.appendChild(span);
          } else if (span.textContent !== words[i] + " ") {
            span.textContent = words[i] + " ";
          }
        }
        const extraSpans = this.currentAssistantMessageContent.querySelectorAll(".karaoke-word");
        extraSpans.forEach((sp) => {
          const idx = parseInt(sp.getAttribute("data-word-idx"), 10);
          if (!isNaN(idx) && idx >= words.length) {
            sp.remove();
          }
        });
      }
    }
  }

  streamAssistantToken(token) {
    this.showTyping(false);
    if (!this.currentAssistantMessageContent) {
      if (!this.currentAssistantMessageWrapper) {
        this.createAssistantTurn();
      }
      const messageText = document.createElement("div");
      messageText.className = "inline-block message-text";
      this.currentAssistantMessageWrapper.insertBefore(messageText, this.currentAssistantTimestamp);
      this.currentAssistantMessageContent = messageText;
    }

    this.currentTurnRawText = (this.currentTurnRawText || "") + token;

    // Parse streaming tokens into punctuated words while preserving punctuation, capitalization, and contractions
    const words = this.currentTurnRawText.trim().split(/\s+/).filter(Boolean);
    if (words.length === 0) return;

    for (let i = 0; i < words.length; i++) {
      const wordText = words[i];
      let span = this.currentAssistantMessageContent.querySelector(`.karaoke-word[data-word-idx="${i}"]`);
      if (!span) {
        span = document.createElement("span");
        span.className = "karaoke-word karaoke-pending";
        span.setAttribute("data-word-idx", i);
        span.textContent = wordText + " ";
        this.currentAssistantMessageContent.appendChild(span);
      } else {
        // Keep punctuated token updated when commas/periods/contractions arrive
        if (span.textContent !== wordText + " ") {
          span.textContent = wordText + " ";
        }
      }
    }
    this.renderedWordCount = Math.max(this.renderedWordCount, words.length);
    this.scrollToBottom();
  }

  showTyping(show, label = "Thinking...") {
    if (!this.typingIndicator) return;
    if (show) {
      if (this.typingText) this.typingText.textContent = label;
      this.typingIndicator.classList.add("active");
    } else {
      this.typingIndicator.classList.remove("active");
    }
    this.scrollToBottom();
  }

  scrollToBottom() {
    if (this.conversationScroll) {
      this.conversationScroll.scrollTop = this.conversationScroll.scrollHeight;
    }
  }

  updateStatus(state, text) {
    if (this.statusIndicator) this.statusIndicator.dataset.state = state;
    if (this.statusText) {
      if (text === "Listening" || state === "active") {
        this.statusText.textContent = "Assistant Ready";
      } else {
        this.statusText.textContent = text;
      }
    }
    if (this.orbStateBadge) this.orbStateBadge.dataset.state = state;
    if (this.orbStateText) {
      if (state === "speaking") this.orbStateText.textContent = "Assistant Speaking";
      else if (state === "listening") this.orbStateText.textContent = "Listening...";
      else if (state === "thinking") this.orbStateText.textContent = "Thinking...";
      else if (state === "error") this.orbStateText.textContent = text;
      else this.orbStateText.textContent = "Assistant Ready";
    }
  }

  /* -------------------------------------------------------------------------- */
  /* Separate Manual Text Input                                                 */
  /* -------------------------------------------------------------------------- */
  sendTextMessage() {
    const text = this.messageInput.value.trim();
    if (!text || !this.ws || this.ws.readyState !== WebSocket.OPEN) return;

    // Ensure audio playback context is initialized and active upon user gesture
    if (!this.playbackContext) {
      this.playbackContext = new (window.AudioContext || window.webkitAudioContext)({
        sampleRate: 24000
      });
      this.playbackAnalyser = this.playbackContext.createAnalyser();
      this.playbackAnalyser.fftSize = 64;
      this.playbackGain = this.playbackContext.createGain();
      this.playbackGain.gain.value = 1.0;
      this.playbackAnalyser.connect(this.playbackGain);
      this.playbackGain.connect(this.playbackContext.destination);
    }
    if (this.playbackContext.state === "suspended") {
      this.playbackContext.resume().catch((e) => console.warn("playbackContext resume error:", e));
    }
    if (this.audioContext && this.audioContext.state === "suspended") {
      this.audioContext.resume().catch((e) => console.warn("audioContext resume error:", e));
    }

    // Send manual text message directly into conversation
    this.appendMessage("user", text);
    this.resetAssistantTurn();
    this.responseFailed = false;
    this.beginResponseWait();
    this.showTyping(true, "Thinking...");

    this.ws.send(JSON.stringify({ type: "text", text: text }));
    this.messageInput.value = "";
  }

  setStopButtonActive(active) {
    if (this.interruptBtn) {
      this.interruptBtn.dataset.state = active ? "active" : "idle";
      this.interruptBtn.classList.toggle("active", Boolean(active));
      this.interruptBtn.setAttribute(
        "title",
        active ? "Stop assistant speech (Active)" : "Stop speech (Idle)"
      );
      const iconInactive = document.getElementById("stopIconInactive");
      const iconActive = document.getElementById("stopIconActive");
      if (iconInactive && iconActive) {
        iconInactive.classList.toggle("hidden", Boolean(active));
        iconActive.classList.toggle("hidden", !active);
      }
    }
    if (this.popoverInterruptBtn) {
      this.popoverInterruptBtn.classList.toggle("active", Boolean(active));
    }
  }

  triggerInterruption() {
    this._playbackSuppressedUntilNextTurn = true;
    this.stopAllPlayback();
    this.setStopButtonActive(false);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "interrupt" }));
    }
  }

  /* -------------------------------------------------------------------------- */
  /* Real Audio Visualizers (Mic Mini Bars & Waveform Oscilloscope)             */
  /* -------------------------------------------------------------------------- */
  /* Real Audio Visualizers (Live VU Meter, Mic Waveform & Oscilloscope)        */
  /* -------------------------------------------------------------------------- */
  initVisualizers() {
    if (!this.micBarsCanvas || !this.waveformCanvas) return;

    const barsCtx = this.micBarsCanvas.getContext("2d");
    const waveCtx = this.waveformCanvas.getContext("2d");
    const micTimeData = new Uint8Array(128);
    const micFreqData = new Uint8Array(64);
    const playTimeData = new Uint8Array(128);
    const monitorBarCount = 64;
    const monitorBarsSmoothed = new Float32Array(monitorBarCount).fill(2);

    const render = () => {
      requestAnimationFrame(render);

      // Real-time word-by-word karaoke synchronization
      this.updateKaraokeHighlights();

      // 1. Microphone Voice Input Measurement (STRICTLY user voice)
      let micRms = 0;
      if (this.micAnalyser && !this.isMuted) {
        this.micAnalyser.getByteTimeDomainData(micTimeData);
        this.micAnalyser.getByteFrequencyData(micFreqData);

        let sumSquares = 0;
        for (let i = 0; i < micTimeData.length; i++) {
          const norm = (micTimeData[i] - 128) / 128.0;
          sumSquares += norm * norm;
        }
        micRms = Math.sqrt(sumSquares / micTimeData.length);
      } else {
        micTimeData.fill(128);
        micFreqData.fill(0);
      }

      // Attack / release filter scaled for speech: silence ~ 0.002, whisper ~ 0.02, voice ~ 0.10+
      const rawTargetLevel = Math.min(1.0, Math.max(0.0, (micRms - 0.0012) * 8.5));
      if (rawTargetLevel > this.smoothedMicLevel) {
        this.smoothedMicLevel = rawTargetLevel; // instant attack
      } else {
        this.smoothedMicLevel = this.smoothedMicLevel * 0.86 + rawTargetLevel * 0.14; // smooth release
      }

      const micPct = Math.min(100, Math.round(this.smoothedMicLevel * 100));
      const isVoiceActive = this.smoothedMicLevel > 0.045 || this.isUserSpeaking;

      // Update Bottom Bar Live VU Meter
      if (this.micMeterBarFill) {
        this.micMeterBarFill.style.width = `${micPct}%`;
      }
      if (this.micMeterPct) {
        this.micMeterPct.textContent = `${micPct}%`;
      }
      if (this.micInputMeterGroup) {
        this.micInputMeterGroup.classList.toggle("speaking", isVoiceActive);
        this.micInputMeterGroup.classList.toggle("active", Boolean(this.micStream && !this.isMuted));
      }
      if (this.micToggleBtn) {
        this.micToggleBtn.classList.toggle("speaking", isVoiceActive);
      }
      if (this.micLiveDot) {
        if (this.isMuted) {
          this.micLiveDot.className = "mic-live-dot";
        } else if (isVoiceActive) {
          this.micLiveDot.className = "mic-live-dot speaking";
        } else if (this.micStream && this.audioContext && this.audioContext.state === "running") {
          this.micLiveDot.className = "mic-live-dot active";
        } else {
          this.micLiveDot.className = "mic-live-dot";
        }
      }
      if (this.micMeterLabel) {
        if (this.isMuted) {
          this.micMeterLabel.textContent = "MUTED";
        } else if (!this.audioContext || this.audioContext.state === "suspended") {
          this.micMeterLabel.textContent = "CLICK MIC";
        } else if (isVoiceActive) {
          this.micMeterLabel.textContent = "VOICE REC";
        } else {
          this.micMeterLabel.textContent = "MIC LIVE";
        }
      }

      // Update Right Panel Mic Monitor Card
      if (this.orbGaugeFill) {
        this.orbGaugeFill.style.width = `${micPct}%`;
      }
      if (this.orbGaugePct) {
        this.orbGaugePct.textContent = `${micPct}%`;
      }
      if (this.micMonitorCard) {
        this.micMonitorCard.classList.toggle("speaking", isVoiceActive);
      }
      if (this.orbVoiceDetection) {
        if (isVoiceActive) {
          this.orbVoiceDetection.innerHTML = '<span style="color:#0891b2;font-weight:700;">● SPEAKING</span>';
        } else if (this.isMuted) {
          this.orbVoiceDetection.innerHTML = '<span style="color:#ef4444;font-weight:600;">Muted</span>';
        } else if (this.audioContext && this.audioContext.state === "suspended") {
          this.orbVoiceDetection.innerHTML = '<span style="color:#f59e0b;font-weight:600;">Click to Enable</span>';
        } else {
          this.orbVoiceDetection.innerHTML = '<span style="color:var(--muted-foreground);">Listening (Silent)</span>';
        }
      }
      if (this.micStreamBadge) {
        if (this.isMuted) {
          this.micStreamBadge.dataset.status = "muted";
          if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Muted";
        } else if (!this.audioContext || this.audioContext.state === "suspended") {
          this.micStreamBadge.dataset.status = "suspended";
          if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Click to Unlock";
        } else if (isVoiceActive) {
          this.micStreamBadge.dataset.status = "speaking";
          if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Speech Streaming";
        } else {
          this.micStreamBadge.dataset.status = "active";
          if (this.micStreamStatusText) this.micStreamStatusText.textContent = "Active (16kHz)";
        }
      }

      // Render dedicated Live Multi-Bar Voice Waveform on orbMicMonitorCanvas
      if (this.orbMicMonitorCanvas) {
        const monCtx = this.orbMicMonitorCanvas.getContext("2d");
        const w = this.orbMicMonitorCanvas.width;
        const h = this.orbMicMonitorCanvas.height;
        const cy = h / 2;
        monCtx.clearRect(0, 0, w, h);

        const barW = 2.2;
        const totalSpacing = w - (monitorBarCount * barW);
        const gap = totalSpacing / (monitorBarCount + 1);
        const baseH = 2.0;

        monCtx.lineCap = "round";
        monCtx.lineWidth = barW;
        monCtx.strokeStyle = this.currentTheme === "light"
          ? "rgba(113, 113, 122, 0.45)"
          : "rgba(161, 161, 170, 0.45)";

        for (let i = 0; i < monitorBarCount; i++) {
          const centerFactor = 1.0 - Math.pow(Math.abs((i / (monitorBarCount - 1)) - 0.5) * 2, 1.4);
          let targetH = baseH;

          if (!this.isMuted && this.micStream && this.smoothedMicLevel > 0.005) {
            const freqIdx = Math.min(micFreqData.length - 1, Math.floor((i / monitorBarCount) * (micFreqData.length * 0.85)));
            const freqVal = (micFreqData[freqIdx] || 0) / 255.0;
            const timeIdx = Math.min(micTimeData.length - 1, Math.floor((i / monitorBarCount) * micTimeData.length));
            const timeVal = Math.abs((micTimeData[timeIdx] - 128) / 128.0);

            const voiceEnergy = (freqVal * 0.65 + timeVal * 0.35) * (0.35 + 0.65 * centerFactor);
            const dynamicScale = Math.min(1.0, this.smoothedMicLevel * 4.5);
            targetH = baseH + Math.round(voiceEnergy * dynamicScale * (h - 8));
          } else if (this.isUserSpeaking) {
            targetH = baseH + Math.round(14 * centerFactor);
          }

          if (targetH > monitorBarsSmoothed[i]) {
            monitorBarsSmoothed[i] = monitorBarsSmoothed[i] * 0.35 + targetH * 0.65;
          } else {
            monitorBarsSmoothed[i] = monitorBarsSmoothed[i] * 0.84 + targetH * 0.16;
          }

          const barH = Math.max(baseH, Math.min(h - 4, monitorBarsSmoothed[i]));
          const bx = gap + i * (barW + gap) + barW / 2;

          monCtx.beginPath();
          monCtx.moveTo(bx, cy - barH / 2);
          monCtx.lineTo(bx, cy + barH / 2);
          monCtx.stroke();
        }
      }

      // 2. Playback / Assistant Speech Measurement (for Specs Oscilloscope only)
      let isPlayingAudio = false;
      if (this.playbackAnalyser && this.isSpeaking) {
        this.playbackAnalyser.getByteTimeDomainData(playTimeData);
        isPlayingAudio = true;
      } else {
        playTimeData.fill(128);
      }

      // 3. Monochromatic Mic Button Visualizer (Pipecat Playground style)
      barsCtx.clearRect(0, 0, this.micBarsCanvas.width, this.micBarsCanvas.height);
      const barCount = 4;
      const barW = 3;
      const gap = 3;
      const totalW = barCount * barW + (barCount - 1) * gap;
      const startX = Math.round((this.micBarsCanvas.width - totalW) / 2);
      const canvasH = this.micBarsCanvas.height;

      const isDark = this.currentTheme !== "light";
      const fgColor = isDark ? "#f4f4f5" : "#18181b";
      const mutedColor = isDark ? "rgba(161, 161, 170, 0.45)" : "rgba(113, 113, 122, 0.45)";

      for (let i = 0; i < barCount; i++) {
        let barH = 3; // resting dot
        let color = mutedColor;

        if (this.isMuted || !this.micStream) {
          barH = 3;
          color = "#ef4444"; // red when muted
        } else if (this.smoothedMicLevel > 0.012) {
          const barMultiplier = [0.85, 1.35, 1.2, 0.8][i];
          const freqBonus = ((micFreqData[i * 2 + 1] || 0) / 255) * 0.4;
          const combined = Math.min(1.0, this.smoothedMicLevel * barMultiplier + freqBonus);
          barH = Math.max(3, Math.min(canvasH - 4, Math.round(combined * (canvasH - 4))));
          color = isVoiceActive ? "#06b6d4" : fgColor;
        } else if (this.isUserSpeaking) {
          barH = 7;
          color = "#06b6d4";
        } else {
          barH = 3;
          color = mutedColor;
        }

        barsCtx.fillStyle = color;
        const y = Math.round((canvasH - barH) / 2);
        barsCtx.beginPath();
        if (barsCtx.roundRect) {
          barsCtx.roundRect(startX + i * (barW + gap), y, barW, barH, 1.5);
        } else {
          barsCtx.rect(startX + i * (barW + gap), y, barW, barH);
        }
        barsCtx.fill();
      }

      // 4. Oscilloscope Waveform (Specs panel)
      waveCtx.clearRect(0, 0, this.waveformCanvas.width, this.waveformCanvas.height);
      waveCtx.lineWidth = 2;

      let waveSourceData = micTimeData;
      if (isPlayingAudio) {
        waveCtx.strokeStyle = "#818cf8"; // Assistant speaking: indigo
        waveSourceData = playTimeData;
      } else if (this.smoothedMicLevel > 0.035 || this.isUserSpeaking) {
        waveCtx.strokeStyle = isDark ? "#38bdf8" : "#0284c7"; // User speaking: sky blue
        waveSourceData = micTimeData;
      } else {
        waveCtx.strokeStyle = isDark ? "#27272a" : "#cbd5e1"; // Idle baseline
        waveSourceData = micTimeData;
      }

      waveCtx.beginPath();
      const sliceWidth = this.waveformCanvas.width / waveSourceData.length;
      let x = 0;

      for (let i = 0; i < waveSourceData.length; i++) {
        const v = waveSourceData[i] / 128.0;
        const y = (v * this.waveformCanvas.height) / 2;

        if (i === 0) waveCtx.moveTo(x, y);
        else waveCtx.lineTo(x, y);

        x += sliceWidth;
      }
      waveCtx.stroke();
    };

    render();
  }

  /* -------------------------------------------------------------------------- */
  /* Fluid WebGL Voice-Powered Orb (Exact VoicePoweredOrb Implementation)        */
  /* -------------------------------------------------------------------------- */
  initVoiceOrb() {
    if (!this.voiceOrbCanvas) return;
    const canvas = this.voiceOrbCanvas;
    const gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: false, antialias: true })
            || canvas.getContext("experimental-webgl", { alpha: true, premultipliedAlpha: false, antialias: true });

    if (!gl) {
      console.warn("WebGL not supported for Voice Orb.");
      return;
    }

    gl.clearColor(0, 0, 0, 0);

    const vertSource = `
      attribute vec2 position;
      attribute vec2 uv;
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = vec4(position, 0.0, 1.0);
      }
    `;

    const fragSource = `
      precision highp float;
      uniform float iTime;
      uniform vec3 iResolution;
      uniform float hue;
      uniform float hover;
      uniform float rot;
      uniform float hoverIntensity;
      uniform float uDark;
      uniform float uScale;
      varying vec2 vUv;

      vec3 rgb2yiq(vec3 c){
        return vec3(dot(c,vec3(0.299,0.587,0.114)), dot(c,vec3(0.596,-0.274,-0.322)), dot(c,vec3(0.211,-0.523,0.312)));
      }

      vec3 yiq2rgb(vec3 c){
        return vec3(c.x+0.956*c.y+0.621*c.z, c.x-0.272*c.y-0.647*c.z, c.x-1.106*c.y+1.703*c.z);
      }

      vec3 adjustHue(vec3 color, float hueDeg){
        float h = hueDeg*3.14159265/180.0;
        vec3 yiq = rgb2yiq(color);
        float cA = cos(h), sA = sin(h);
        float i = yiq.y*cA - yiq.z*sA;
        float q = yiq.y*sA + yiq.z*cA;
        yiq.y = i;
        yiq.z = q;
        return yiq2rgb(yiq);
      }

      vec3 hash33(vec3 p3){
        p3 = fract(p3*vec3(0.1031,0.11369,0.13787));
        p3 += dot(p3, p3.yxz+19.19);
        return -1.0 + 2.0*fract(vec3(p3.x+p3.y, p3.x+p3.z, p3.y+p3.z)*p3.zyx);
      }

      float snoise3(vec3 p){
        const float K1 = 0.333333333;
        const float K2 = 0.166666667;
        vec3 i = floor(p + (p.x+p.y+p.z)*K1);
        vec3 d0 = p - (i - (i.x+i.y+i.z)*K2);
        vec3 e = step(vec3(0.0), d0 - d0.yzx);
        vec3 i1 = e*(1.0 - e.zxy);
        vec3 i2 = 1.0 - e.zxy*(1.0 - e);
        vec3 d1 = d0 - (i1 - K2);
        vec3 d2 = d0 - (i2 - K1);
        vec3 d3 = d0 - 0.5;
        vec4 h = max(0.6 - vec4(dot(d0,d0),dot(d1,d1),dot(d2,d2),dot(d3,d3)), 0.0);
        vec4 n = h*h*h*h*vec4(dot(d0,hash33(i)), dot(d1,hash33(i+i1)), dot(d2,hash33(i+i2)), dot(d3,hash33(i+1.0)));
        return dot(vec4(31.316), n);
      }

      vec4 extractAlpha(vec3 c){
        float a = max(max(c.r,c.g),c.b);
        return vec4(c.rgb/(a+1e-5), a);
      }

      const vec3 baseColor1 = vec3(0.611765, 0.262745, 0.996078);
      const vec3 baseColor2 = vec3(0.298039, 0.760784, 0.913725);
      const vec3 baseColor3 = vec3(0.062745, 0.078431, 0.600000);

      const vec3 lightColor1 = vec3(0.482, 0.157, 0.929);
      const vec3 lightColor2 = vec3(0.075, 0.553, 0.847);
      const vec3 lightColor3 = vec3(0.427, 0.490, 0.973);

      const float innerRadius = 0.6;
      const float noiseScale = 0.65;

      float light1(float it, float at, float d){ return it/(1.0 + d*at); }
      float light2(float it, float at, float d){ return it/(1.0 + d*d*at); }

      vec4 draw(vec2 uv){
        bool dark = uDark > 0.5;
        vec3 color1 = adjustHue(dark ? baseColor1 : lightColor1, hue);
        vec3 color2 = adjustHue(dark ? baseColor2 : lightColor2, hue);
        vec3 color3 = adjustHue(dark ? baseColor3 : lightColor3, hue);

        float ang = atan(uv.y, uv.x);
        float len = length(uv);
        float invLen = len > 0.0 ? 1.0/len : 0.0;

        float n0 = snoise3(vec3(uv*noiseScale, iTime*0.5))*0.5 + 0.5;
        float r0 = mix(mix(innerRadius,1.0,0.4), mix(innerRadius,1.0,0.6), n0);
        r0 = 0.8 + (r0 - 0.8)*uScale*uScale;

        float d0 = distance(uv, (r0*invLen)*uv);
        float v0 = light1(1.0, 10.0, d0);
        v0 *= smoothstep(r0*1.05, r0, len);
        float cl = cos(ang + iTime*2.0)*0.5 + 0.5;

        float a = iTime*-1.0;
        vec2 pos = vec2(cos(a), sin(a))*r0;
        float d = distance(uv, pos);
        float v1 = light2(1.5, 5.0, d);
        v1 *= light1(1.0, 50.0, d0);

        float v2 = smoothstep(1.0, mix(innerRadius,1.0,n0*0.5), len);
        float v3 = smoothstep(innerRadius, mix(innerRadius,1.0,0.5), len);

        vec3 col = mix(color1, color2, cl);
        col = mix(color3, col, v0);

        if (dark) {
          col = (col + v1)*v2*v3;
          col = clamp(col,0.0,1.0);
          return extractAlpha(col);
        }

        vec3 base = mix(color1, color2, cl);
        vec3 cd = adjustHue(baseColor3, hue);
        vec3 inten = (mix(cd, base, v0) + v1)*v2*v3;
        float ia = clamp(max(max(inten.r,inten.g),inten.b), 0.0, 1.0);
        float alpha = min(pow(ia, 5.0)*1.7, 1.0);
        alpha *= smoothstep(r0*1.02, r0*0.985, len);
        vec3 outc = base*(1.0 - 0.5*clamp(v1, 0.0, 1.0));
        return vec4(clamp(outc,0.0,1.0), alpha);
      }

      vec4 mainImage(vec2 fragCoord){
        vec2 center = iResolution.xy*0.5;
        float size = min(iResolution.x, iResolution.y);
        vec2 uv = (fragCoord - center)/size*2.0;

        float s = sin(rot), c = cos(rot);
        uv = vec2(c*uv.x - s*uv.y, s*uv.x + c*uv.y);

        float l0 = length(uv);
        uv *= (l0 + (1.0 - uScale))/max(l0, 0.0001);

        uv.x += hover*hoverIntensity*0.1*uScale*uScale*sin(uv.y*10.0 + iTime);
        uv.y += hover*hoverIntensity*0.1*uScale*uScale*sin(uv.x*10.0 + iTime);

        return draw(uv);
      }

      void main(){
        vec4 col = mainImage(vUv*iResolution.xy);
        if (uDark > 0.5) {
          gl_FragColor = vec4(col.rgb*col.a, col.a);
        } else {
          gl_FragColor = col;
        }
      }
    `;

    const createShader = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        console.error("Shader compile error:", gl.getShaderInfoLog(s));
        gl.deleteShader(s);
        return null;
      }
      return s;
    };

    const vs = createShader(gl.VERTEX_SHADER, vertSource);
    const fs = createShader(gl.FRAGMENT_SHADER, fragSource);
    if (!vs || !fs) return;

    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      console.error("Program link error:", gl.getProgramInfoLog(prog));
      return;
    }
    gl.useProgram(prog);

    // Fullscreen triangle: position (x,y) + uv (u,v)
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([
      -1, -1,  0, 0,
       3, -1,  2, 0,
      -1,  3,  0, 2
    ]), gl.STATIC_DRAW);

    const pLoc = gl.getAttribLocation(prog, "position");
    const uLoc = gl.getAttribLocation(prog, "uv");
    gl.enableVertexAttribArray(pLoc);
    gl.vertexAttribPointer(pLoc, 2, gl.FLOAT, false, 16, 0);
    gl.enableVertexAttribArray(uLoc);
    gl.vertexAttribPointer(uLoc, 2, gl.FLOAT, false, 16, 8);

    const U = {};
    ["iTime", "iResolution", "hue", "hover", "rot", "hoverIntensity", "uDark", "uScale"].forEach((n) => {
      U[n] = gl.getUniformLocation(prog, n);
    });

    let currentRot = 0;
    let lastTime = performance.now();
    let blendOn = null;
    const playData = new Uint8Array(64);

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2.0);
      const width = canvas.clientWidth || 310;
      const height = canvas.clientHeight || 310;
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform3f(U.iResolution, canvas.width, canvas.height, canvas.width / canvas.height);
    };
    resize();
    window.addEventListener("resize", resize);

    const render = (now) => {
      requestAnimationFrame(render);

      const dt = Math.min((now - lastTime) * 0.001, 0.1);
      lastTime = now;

      // Dynamic theme sync
      const rootTheme = document.documentElement.getAttribute("data-theme");
      const isDark = rootTheme === "dark" || (rootTheme !== "light" && window.matchMedia("(prefers-color-scheme: dark)").matches);

      if (isDark !== blendOn) {
        blendOn = isDark;
        if (isDark) {
          gl.enable(gl.BLEND);
          gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        } else {
          gl.disable(gl.BLEND);
        }
      }

      let voiceLevel = 0;

      // Assistant Speech Reactivity ONLY (The orb strictly reacts to the agent, NEVER to user mic)
      if (this.playbackAnalyser && this.isSpeaking) {
        this.playbackAnalyser.getByteFrequencyData(playData);
        let sum = 0;
        for (let i = 0; i < playData.length; i++) {
          const val = playData[i] / 255;
          sum += val * val;
        }
        const rms = Math.sqrt(sum / playData.length);
        voiceLevel = Math.min(rms * 1.5 * 3.0, 1.0);
      } else if (this.statusIndicator && this.statusIndicator.dataset.state === "thinking") {
        voiceLevel = 0.25;
      }

      const baseRotationSpeed = 0.3;
      const maxRotationSpeed = 1.2;
      const maxHoverIntensity = 0.8;
      const voiceRotationSpeed = baseRotationSpeed + voiceLevel * maxRotationSpeed * 2.0;

      if (voiceLevel > 0.05) {
        currentRot += dt * voiceRotationSpeed;
      } else {
        currentRot += dt * baseRotationSpeed * 0.4;
      }

      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.useProgram(prog);

      gl.uniform1f(U.iTime, now * 0.001);
      gl.uniform3f(U.iResolution, canvas.width, canvas.height, canvas.width / canvas.height);
      gl.uniform1f(U.hue, 0.0); // Exact color palette from user specification
      gl.uniform1f(U.uDark, isDark ? 1.0 : 0.0);
      gl.uniform1f(U.uScale, 0.79);
      gl.uniform1f(U.hover, Math.min(voiceLevel * 2.0, 1.0));
      gl.uniform1f(U.rot, currentRot);
      gl.uniform1f(U.hoverIntensity, Math.min(voiceLevel * maxHoverIntensity * 0.8, maxHoverIntensity));

      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };

    requestAnimationFrame(render);
  }


  /* -------------------------------------------------------------------------- */
  /* UI Event Listeners                                                         */
  /* -------------------------------------------------------------------------- */
  setupEventListeners() {
    // Theme toggle
    if (this.themeToggleBtn) {
      this.themeToggleBtn.addEventListener("click", () => this.toggleTheme());
    }

    // Refresh / Reconnect
    if (this.closeDemoBtn) {
      this.closeDemoBtn.addEventListener("click", () => {
        if (this.ws) this.ws.close();
        this.connectWebSocket();
      });
    }

    // Separate manual text input
    if (this.sendBtn) {
      this.sendBtn.addEventListener("click", () => this.sendTextMessage());
    }
    if (this.messageInput) {
      this.messageInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter") this.sendTextMessage();
      });
    }

    // Mic Toggle
    if (this.micToggleBtn) {
      this.micToggleBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await this.toggleMute();
      });
    }

    // Resume Web Audio contexts on initial user interaction, then remove listeners
    const unlockAudio = async () => {
      await this.unlockAudioContexts();
      if (
        this.audioContext &&
        this.audioContext.state === "running" &&
        this.playbackContext &&
        this.playbackContext.state === "running"
      ) {
        document.removeEventListener("click", unlockAudio);
        document.removeEventListener("keydown", unlockAudio);
        document.removeEventListener("touchstart", unlockAudio);
      }
    };
    document.addEventListener("click", unlockAudio);
    document.addEventListener("keydown", unlockAudio);
    document.addEventListener("touchstart", unlockAudio);

    // Microphone Activation Banner button
    if (this.bannerActivateMicBtn) {
      this.bannerActivateMicBtn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await this.unlockAudioContexts();
      });
    }

    // Audio Input Device Selectors
    const onDeviceChange = async (e) => {
      await this.switchMicrophoneDevice(e.target.value);
    };
    if (this.settingsMicDeviceSelect) this.settingsMicDeviceSelect.addEventListener("change", onDeviceChange);
    if (this.popoverMicDeviceSelect) this.popoverMicDeviceSelect.addEventListener("change", onDeviceChange);

    // Audio Input Digital Boost Sliders
    const onGainInput = (e) => {
      this.setMicGain(e.target.value);
    };
    if (this.settingsMicGainSlider) this.settingsMicGainSlider.addEventListener("input", onGainInput);
    if (this.popoverMicGainSlider) this.popoverMicGainSlider.addEventListener("input", onGainInput);

    // Interrupt Buttons
    if (this.interruptBtn) {
      this.interruptBtn.addEventListener("click", () => this.triggerInterruption());
    }
    if (this.popoverInterruptBtn) {
      this.popoverInterruptBtn.addEventListener("click", () => {
        this.triggerInterruption();
        this.audioMenuPopover.classList.add("hidden");
      });
    }

    // Dynamic Popover Positioning & Toggle
    const positionPopover = () => {
      if (!this.audioOptionsBtn || !this.audioMenuPopover) return;
      const rect = this.audioOptionsBtn.getBoundingClientRect();
      const popoverWidth = 300;
      let left = rect.right - popoverWidth;
      if (left < 12) left = 12;
      const bottom = Math.max(12, window.innerHeight - rect.top + 8);
      this.audioMenuPopover.style.position = "fixed";
      this.audioMenuPopover.style.bottom = `${bottom}px`;
      this.audioMenuPopover.style.left = `${left}px`;
      this.audioMenuPopover.style.right = "auto";
      this.audioMenuPopover.style.zIndex = "1000";
    };

    if (this.audioOptionsBtn) {
      this.audioOptionsBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        const willOpen = this.audioMenuPopover.classList.contains("hidden");
        if (willOpen) {
          positionPopover();
          this.audioMenuPopover.classList.remove("hidden");
        } else {
          this.audioMenuPopover.classList.add("hidden");
        }
      });
    }

    document.addEventListener("click", (e) => {
      if (
        this.audioMenuPopover &&
        !this.audioMenuPopover.classList.contains("hidden") &&
        !this.audioMenuPopover.contains(e.target) &&
        !this.audioOptionsBtn.contains(e.target)
      ) {
        this.audioMenuPopover.classList.add("hidden");
      }
    });

    window.addEventListener("resize", () => {
      if (this.audioMenuPopover && !this.audioMenuPopover.classList.contains("hidden")) {
        positionPopover();
      }
    });

    // Copy pipeline code button
    const copyCodeBtn = document.getElementById("copyCodeBtn");
    if (copyCodeBtn) {
      copyCodeBtn.addEventListener("click", () => {
        const codeText = document.querySelector("#viewCode pre code")?.textContent || "";
        navigator.clipboard.writeText(codeText).then(() => {
          copyCodeBtn.textContent = "Copied!";
          setTimeout(() => { copyCodeBtn.textContent = "Copy Code"; }, 2000);
        }).catch(() => {
          copyCodeBtn.textContent = "Copied!";
          setTimeout(() => { copyCodeBtn.textContent = "Copy Code"; }, 2000);
        });
      });
    }

    // Sub-Tabs
    const switchSubTab = (activeTab, activeView) => {
      [this.subTabOrb, this.subTabSpecs, this.subTabSettings].forEach((t) => {
        if (t) t.classList.remove("active");
      });
      [this.viewOrb, this.viewSpecs, this.viewSettings].forEach((v) => {
        if (v) v.classList.remove("active");
      });
      if (activeTab) activeTab.classList.add("active");
      if (activeView) activeView.classList.add("active");
    };

    if (this.subTabOrb) {
      this.subTabOrb.addEventListener("click", () => switchSubTab(this.subTabOrb, this.viewOrb));
    }
    if (this.subTabSpecs) {
      this.subTabSpecs.addEventListener("click", () => switchSubTab(this.subTabSpecs, this.viewSpecs));
    }
    if (this.subTabSettings) {
      this.subTabSettings.addEventListener("click", () => switchSubTab(this.subTabSettings, this.viewSettings));
    }

    // Mobile tabs
    if (this.tabConversation && this.tabCode) {
      this.tabConversation.addEventListener("click", () => {
        this.tabConversation.classList.add("aria-pressed");
        this.tabCode.classList.remove("aria-pressed");
        this.panelConversation.classList.remove("mobile-hidden");
        this.panelCode.classList.remove("mobile-active");
      });

      this.tabCode.addEventListener("click", () => {
        this.tabCode.classList.add("aria-pressed");
        this.tabConversation.classList.remove("aria-pressed");
        this.panelConversation.classList.add("mobile-hidden");
        this.panelCode.classList.add("mobile-active");
      });
    }

    // Voice Selection changes
    if (this.settingsVoiceSelect) {
      this.settingsVoiceSelect.addEventListener("change", (e) => this.changeVoice(e.target.value));
    }
    if (this.popoverVoiceSelect) {
      this.popoverVoiceSelect.addEventListener("change", (e) => this.changeVoice(e.target.value));
    }

    // Settings save handler
    if (this.saveAllSettingsBtn) {
      this.saveAllSettingsBtn.addEventListener("click", () => {
        if (this.settingsVoiceSelect) {
          this.changeVoice(this.settingsVoiceSelect.value);
        }
      });
    }
  }

  injectTestSpeech() {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      console.log("Requesting server to inject test speech audio...");
      this._isInjectingTest = true;
      setTimeout(() => { this._isInjectingTest = false; }, 5500);
      this.updateStatus("listening", "Simulated Voice Active...");
      this.ws.send(JSON.stringify({ type: "inject_test_speech" }));
      if (this.audioMenuPopover) {
        this.audioMenuPopover.classList.add("hidden");
      }
    } else {
      console.warn("WebSocket not connected. Reconnecting...");
      this.connectWebSocket();
    }
  }
}

// Start application
window.addEventListener("DOMContentLoaded", () => {
  window.app = new VoiceAssistantApp();
});
