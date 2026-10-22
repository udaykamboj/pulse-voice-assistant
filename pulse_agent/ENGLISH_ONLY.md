# English-only voice interface

Update: the browser now runs the actual PulseAgent rather than the demo described below. English-only instructions are applied after exact Core reinjection on every request; sentence/script checks precede chat/TTS. See [current wiring and tests](BROWSER_INTEGRATION.md). The earlier 47-test and Voice Orb screenshot evidence below is historical.

The existing voice interface now builds its first model instruction in English at the verified LightAgent request hook. It replaces the generated framework system wrapper, supplies the actual user text directly and keeps saved preference values under English background-context labels. Tools, skills, retrieval and tool-result continuations remain available.

The final request payload removes unwanted framework characters recursively, including native tool metadata. The common assistant bridge rejects non-English scripts before sending text to either the browser or TTS, drops the rest of that rejected response and reports an English error. The next response resets the check. No translation request, extra model call or vendor patch is used.

All owned Python, JavaScript, HTML, CSS and Swift source files were scanned: zero unwanted ideographic characters remain. Tests use script-range checks without foreign-language literals. All 47 local app tests pass, including actual native request/continuation checks and proof that rejected text reaches neither chat nor TTS. Live-model wording remains a separate verification.

The server was restarted. An actual browser `hi` received an English model reply and returned to Assistant Ready. The older conversation tab was refreshed and its visible text checked. Screenshot: `artifacts/voice-ui-english-only.png`; current audit: `artifacts/english_only_status.json`.
