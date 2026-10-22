const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const timers = new Map();
let timerId = 0;
const context = vm.createContext({ window: { addEventListener() {} }, console,
  setTimeout(fn) { timers.set(++timerId, fn); return timerId; },
  clearTimeout(id) { timers.delete(id); } });
vm.runInContext(fs.readFileSync("src/web/static/app.js", "utf8") +
  "\nglobalThis.VoiceAssistantApp = VoiceAssistantApp;", context);
const app = Object.create(context.VoiceAssistantApp.prototype);
app.scrollToBottom = () => {};
app.appendMessage = (_, text) => { app.appended = text; };
app.startLiveUserSpeech = () => {
  app.currentLiveUserTextElement = {
    textContent: "", classList: { remove() {} },
    closest() { return { classList: { remove() {} }, remove: () => { this.removed = true; } }; }
  };
};
app.updateStatus = () => {};
app.handleJsonMessage({ type: "user_started_speaking", utterance_id: 1 });
assert.ok(app.currentLiveUserTextElement, "Speech detection should immediately show a live bubble");
app.updateLiveUserInterim("Hello", 1);
const first = app.currentLiveUserTextElement;
app.updateLiveUserInterim("Hello world", 1);
app.updateLiveUserInterim("Hello", 1);
assert.equal(first.textContent, "Hello world", "New decode passes must not rewind the preview");
app.updateLiveUserInterim("Next sentence", 3);
const second = app.currentLiveUserTextElement;
app.finalizeUserSpeech("Hello world.", 1);
assert.equal(first.textContent, "Hello world.");
assert.equal(second.textContent, "Next sentence");
assert.equal(app.currentLiveUserTextElement, second);
app.finalizeUserSpeech("Next sentence.", 3);
assert.equal(app.currentLiveUserTextElement, null);
app.updateLiveUserInterim("Speculation", 5);
const empty = app.currentLiveUserTextElement;
app.finalizeUserSpeech("", 5);
assert.equal(empty.removed, true);
assert.equal(app.liveUtterances.size, 0);
console.log("Live transcription UI checks passed");

// A failed or empty response must finish even when no TTS/token event arrives.
const lifecycle = Object.create(context.VoiceAssistantApp.prototype);
lifecycle.showTyping = (show) => { lifecycle.thinking = show; };
lifecycle.updateStatus = (state) => { lifecycle.status = state; };
lifecycle.setStopButtonActive = () => {};
lifecycle.appendMessage = (role, text) => { lifecycle.notice = { role, text }; };
lifecycle.handleJsonMessage({ type: "response_start" });
assert.equal(lifecycle.thinking, true);
lifecycle.handleJsonMessage({ type: "error", code: "free_daily_quota", error: "Free daily quota reached." });
assert.equal(lifecycle.thinking, false);
assert.equal(lifecycle.status, "error");
assert.deepEqual(lifecycle.notice, { role: "system", text: "Free daily quota reached." });
lifecycle.handleJsonMessage({ type: "response_end" });
assert.equal(lifecycle.thinking, false);
assert.equal(lifecycle.status, "error", "Completion must not hide a failed reply");
lifecycle.handleJsonMessage({ type: "response_start" });
lifecycle.responseHasText = true;
lifecycle.handleJsonMessage({ type: "response_end" });
assert.equal(lifecycle.thinking, false);
assert.equal(lifecycle.status, "active");
lifecycle.handleJsonMessage({ type: "error", code: "pipeline_error", error: "PRIVATE SDK payload" });
assert.ok(!lifecycle.notice.text.includes("PRIVATE"));
lifecycle.handleJsonMessage({ type: "response_start" });
lifecycle.handleJsonMessage({ type: "response_end" });
assert.ok(lifecycle.notice.text.includes("without a reply"));
lifecycle.handleJsonMessage({ type: "response_start" });
timers.get(lifecycle.responseTimer)();
assert.equal(lifecycle.thinking, false);
assert.equal(lifecycle.awaitingResponse, false);
assert.ok(lifecycle.notice.text.includes("did not arrive"));
console.log("Response completion and error UI checks passed");

const speechWait = Object.create(context.VoiceAssistantApp.prototype);
speechWait.currentLiveUserTextElement = {textContent:"Live words"};
speechWait.showTyping = (show, label) => { speechWait.waitLabel = label; };
speechWait.updateStatus = (state, label) => { speechWait.status = state; };
speechWait.handleJsonMessage({type:"user_stopped_speaking"});
assert.equal(speechWait.waitLabel, "Transcribing...");
assert.equal(speechWait.status, "transcribing");
console.log("Speech recognition wait UI check passed");
const readiness = Object.create(context.VoiceAssistantApp.prototype);
const readinessNotices = [];
readiness.appendMessage = (role,text) => readinessNotices.push(text);
readiness.updateSttReadiness(false);
readiness.updateSttReadiness(false);
assert.equal(readinessNotices.length, 1);
assert.ok(readinessNotices[0].includes("type meanwhile"));
readiness.updateSttReadiness(true);
assert.equal(readinessNotices.length, 2);
assert.equal(readinessNotices[1], "Voice input is ready.");

// End and observer error notifications can arrive in either order.
let notices = 0;
lifecycle.appendMessage = () => { notices++; };
lifecycle.handleJsonMessage({type: "response_start"});
lifecycle.handleJsonMessage({type: "response_end", failed: true});
assert.equal(notices, 0, "A known failure must not invent an empty-reply error");
lifecycle.handleJsonMessage({type: "error", code: "model_timeout", error: "Timed out."});
assert.equal(notices, 1);
