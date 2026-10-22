# Faster responses implemented; one-second acceptance not achieved

**Credential follow-up:** the user supplied a replacement key; a minimal free-model test now succeeds at reported cost 0. Earlier quota failures below remain historical. See [credential update](CREDENTIAL_UPDATE.md). No new full-agent acceptance result is claimed.

The active free model is **`nvidia/nemotron-3.5-lightning:free`**, with reasoning off. Pulse still uses the pinned LightAgent, full approved Core and supporting library, all five tools, sentence filtering and retention controls. The generic local acknowledgment remains disabled.

Changes: prepare the agent when a session opens; reuse an HTTP/2 pool with 120-second keepalive; warm the stable Core/tool prefix once at startup; retrieve passages by heading relevance without padding with unrelated text; ask for a useful first sentence of eight words or fewer; release completed text before the trailing usage event while preserving native usage accounting.

Latest automatic-tool-selection screen (three attempts of each type):

| Response | Backend first accepted model sentence | Estimated speech end to model audio |
|---|---:|---:|
| Normal | 293–505 ms | **693–905 ms** |
| After tool result | 676–1,117 ms | **1,076–1,517 ms** |

These are real provider/backend timings plus **fixed assumptions of 200 ms for STT and 200 ms for TTS**. Actual device audio is unmeasured. Tool-start acknowledgment events are reported separately and do not establish substantive answer latency. The six-turn screen is not a 30-run acceptance result.

The larger benchmark recorded all **30 normal and 30 tool attempts**. Two normal replies completed at 715 and 799 ms estimated audio; **58 attempts failed with the provider's daily free-quota error**. The suite fails. Final terminal-delta cleanup was locally verified after those real samples; their original runtime fingerprints are preserved, so they are not relabeled as final acceptance evidence.

**66 local tests pass.** The under-one-second requirement for every message remains unmet, especially for tool content and quota failures. Top-two full behavior verification and actual audio measurements remain incomplete. No key file or existing voice service was modified; Phase 5 has not started.

[Performance report and evidence](PERFORMANCE_REPORT.md) · [Free-only configuration](FREE_ONLY.md) · [Original Checkpoint 4 snapshot](CHECKPOINT_4.md)

```sh
cd '/Users/udaykamboj/voice copy/pulse_agent'
/Library/Developer/CommandLineTools/usr/bin/make test
# Real free-provider calls; currently blocked by daily free quota:
PYTHONPATH=..:. ../.venv/bin/python -m pulse_agent.benchmarks.latency --candidate openrouter_lightning_free --runs 30 --allow-live
```
