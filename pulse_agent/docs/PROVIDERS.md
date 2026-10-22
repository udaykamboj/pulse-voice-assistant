# Current policy: free models only

The latest user correction supersedes the paid/direct candidate plan below. Active configuration: `nvidia/nemotron-3.5-lightning:free`, reasoning disabled, temperature zero, zero prompt/completion price ceiling and no paid fallback. The live catalog did not list `openai/gpt-oss-20b:free`; its indexed older page is not proof of current availability. The random free-router experiment is historical; current inference requests the explicit Lightning free ID, and every returned model ID is recorded. Free access worked with the existing exhausted-cap key and returned `usage.cost: 0`.

Sources: [free variants](https://openrouter.ai/docs/guides/routing/model-variants/free), [free router](https://openrouter.ai/docs/guides/routing/routers/free-router), [price and latency routing](https://openrouter.ai/docs/guides/routing/provider-selection), [live catalog](https://openrouter.ai/api/v1/models). See [free-only evidence and limitations](../FREE_ONLY.md).

## Free candidate results

Lightning completed native streaming and tool continuation with reasoning-token usage zero. MiniMax requires reasoning; the supported lowest effort `low` is used. Its free provider accepts native auto tool choice, but rejects the harness values `none` and forced named tools (404); these diagnostic failures are retained. Its native-auto screen was slower than Lightning. Gemma and Xing encountered rate/endpoint errors. Cohere truncated a normal response and failed to call the requested tool. None is certified as a behavior winner from screening. See [current performance](../PERFORMANCE_REPORT.md), saved catalog excerpts and actual usage in `artifacts/`.

All hosted calls pass through the same zero-price guard. HTTP/2 and one isolated synthetic startup warm-up are enabled. Cache hits are counted from returned usage only. Daily free quota is now exhausted; additional synthetic calls have stopped. No keys or spending limits were changed.

## Historical paid candidate plan — disabled, not sent

# Provider verification and limits

Checked against official documentation on October 21, 2026. No model identifier was inferred from a nickname.

| Profile | Verified API identifier | Streaming / reasoning / caching |
|---|---|---|
| Small Claude, direct | `claude-haiku-5-5` | Native Messages SSE; thinking disabled, effort low. Static Core uses an explicit ephemeral cache breakpoint. Haiku 5.5 minimum cacheable prompt is 512 native tokens. |
| Fast host, direct | Groq `openai/gpt-oss-120b` | OpenAI-compatible SSE, reasoning_effort low; off is not supported for this model. Groq documents automatic prefix caching. |
| Same model as baseline, direct host | Groq `openai/gpt-oss-20b` | Same low-effort and automatic-cache behavior. This direct-host row is separate from the historical router baseline. |
| Historical comparison only | OpenRouter `openai/gpt-oss-20b` | Existing credential preserved; low effort requested, reasoning text excluded. Never counted as a direct-provider candidate. |

Sources: [Claude models](https://platform.claude.com/docs/en/models/overview), [Haiku 5.5](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [effort and disabling thinking](https://platform.claude.com/docs/en/build-with-claude/effort), [Claude streaming](https://platform.claude.com/docs/en/build-with-claude/streaming), [Claude caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching), [Groq models](https://console.groq.com/docs/models), [Groq reasoning](https://console.groq.com/docs/reasoning), [Groq caching](https://console.groq.com/docs/prompt-caching).

Anthropic's OpenAI compatibility layer does not support prompt caching, so the application uses a native Messages transport adapter returning the verified chunk shape to LightAgent. This is not a vendor patch. See [compatibility limitations](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk). Native Claude transport has format unit tests; actual Claude/Groq calls remain unverified until their own credentials are available. An OpenRouter key does not authenticate to those vendors' direct endpoints.

The profiles use documented global endpoints. No nearest compute region is asserted from the Mac timezone or an edge response header; confirm regional account/routing options before a qualifying regional benchmark. A successful `/models` request warms the HTTP pool for future direct benchmark runs. The first historical comparison run used a reused client without this preflight; its initial cold request is retained and explicitly labeled as a limitation, not silently discarded.

Cache hits are established only by returned usage fields: Claude `cache_read_input_tokens` / `cache_creation_input_tokens`, or `prompt_tokens_details.cached_tokens`. These counts and provider-returned model IDs are saved per run. API support is not proof of an observed cache hit. Core uses the selected GPT-OSS tokenizer for local budgeting; native Claude usage/token-count checks still need actual credentials. Local counts are not represented as Claude-native counts.

Live default output cap: 256 tokens, configurable within a bounded range. Truncation is a deterministic failure in the dummy suite; longer legitimate replies and tone still need human review. No candidate is accepted until current-policy latency, actual integration and top-two behavior evidence qualify. The free Lightning configuration is provisional; paid direct measurements are no longer required by the current model policy.
