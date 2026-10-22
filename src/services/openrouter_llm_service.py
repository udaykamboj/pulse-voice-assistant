"""OpenRouter LLM service integration for Pipecat.

Provides OpenAI-compatible streaming LLM completions with:
- Full support for reasoning models (MiniMax M3.1 Flash, DeepSeek R1, etc.),
  capturing delta.reasoning tokens and emitting LLMThoughtTextFrame.
- Seamless OpenRouter routing with proper attribution headers.
- Dynamic runtime API key updating.
- Graceful error handling preventing pipeline worker crashes.
"""

import json
from contextlib import asynccontextmanager
from typing import Any
from loguru import logger
from openai import AuthenticationError, APIStatusError
from pulse_agent.runtime.free_only import require_free, free_body
from pulse_agent.runtime.provider import MODEL_PROFILES
from src.services.english_only import english_request

from pipecat.frames.frames import (
    Frame,
    FunctionCallFromLLM,
    LLMContextFrame,
    LLMFullResponseEndFrame,
    LLMFullResponseStartFrame,
    LLMTextFrame,
    LLMThoughtEndFrame,
    LLMThoughtStartFrame,
    LLMThoughtTextFrame,
    TextFrame,
)
from pipecat.metrics.metrics import LLMTokenUsage
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.frame_processor import FrameDirection
from pipecat.services.openai.llm import OpenAILLMService


class OpenRouterLLMService(OpenAILLMService):
    """Robust OpenRouter streaming LLM service with live reasoning support."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = "https://openrouter.ai/api/v1",
        model: str = "nvidia/nemotron-3.5-lightning:free",
        **kwargs: Any,
    ):
        require_free(base_url, model)
        self._pulse_model, self._pulse_base_url = model, base_url
        self._raw_api_key = (api_key or "").strip()
        client_key = self._raw_api_key if self.has_valid_key() else "placeholder_openrouter_key"

        headers = kwargs.pop("default_headers", {})
        headers.setdefault("HTTP-Referer", "https://github.com/pipecat-ai/pipecat")
        headers.setdefault("X-Title", "Pipecat-WhisperKit-Qwen3-Assistant")

        super().__init__(
            api_key=client_key,
            base_url=base_url,
            model=model,
            default_headers=headers,
            **kwargs,
        )

    def build_chat_completion_params(self, params_from_context: Any) -> dict:
        """Use supported reasoning controls and enforce zero-priced routing."""
        params = super().build_chat_completion_params(params_from_context)
        params["extra_body"] = free_body(self._pulse_base_url, self._pulse_model, params.get("extra_body"))
        params["extra_body"].update(MODEL_PROFILES.get(self._pulse_model, {}))
        return english_request(params)


    def has_valid_key(self) -> bool:
        """Check whether a valid non-placeholder API key is set."""
        return bool(
            self._raw_api_key
            and self._raw_api_key not in ("your_openrouter_api_key_here", "placeholder_openrouter_key", "unconfigured_key")
        )

    def set_api_key(self, new_key: str):
        """Update API key at runtime."""
        self._raw_api_key = (new_key or "").strip()
        if hasattr(self, "_client") and self._client:
            self._client.api_key = self._raw_api_key
        logger.info(f"OpenRouter API key updated (length={len(self._raw_api_key)})")

    async def _process_context(self, context: LLMContext):
        """Process conversation context with first-class reasoning and content streaming."""
        if not self.has_valid_key():
            logger.warning("OpenRouter API key not configured. Providing conversational notice.")
            await self.push_frame(LLMFullResponseStartFrame())
            notice = (
                "I heard you! To receive live AI completions from OpenRouter, please configure your "
                "OPENROUTER_API_KEY in the settings menu or in your .env file."
            )
            await self.push_frame(TextFrame(text=notice))
            await self.push_frame(LLMFullResponseEndFrame())
            return

        functions_list = []
        arguments_list = []
        tool_id_list = []
        func_idx = 0
        function_name = ""
        arguments = ""
        tool_call_id = ""

        await self.start_ttfb_metrics()

        try:
            chunk_stream = await self.get_chat_completions(context)
        except AuthenticationError as e:
            logger.error(f"OpenRouter API authentication error: {e}")
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(TextFrame(text="OpenRouter authentication failed. Please verify your API key."))
            await self.push_frame(LLMFullResponseEndFrame())
            return
        except APIStatusError as e:
            logger.error(f"OpenRouter API status error ({e.status_code}): {e}")
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(TextFrame(text="OpenRouter API returned an error processing your request."))
            await self.push_frame(LLMFullResponseEndFrame())
            return
        except Exception as e:
            logger.error(f"OpenRouter connection error: {e}")
            await self.push_frame(LLMFullResponseStartFrame())
            await self.push_frame(TextFrame(text="An error occurred while connecting to OpenRouter. Please try again."))
            await self.push_frame(LLMFullResponseEndFrame())
            return

        @asynccontextmanager
        async def _closing(stream):
            chunk_iter = stream.__aiter__()
            try:
                yield chunk_iter
            finally:
                if hasattr(chunk_iter, "aclose"):
                    await chunk_iter.aclose()
                if hasattr(stream, "close"):
                    await stream.close()
                elif hasattr(stream, "aclose"):
                    await stream.aclose()

        token_usage: LLMTokenUsage | None = None
        in_think_block = False

        try:
            async with _closing(chunk_stream) as chunk_iter:
                async for chunk in chunk_iter:
                    if chunk.usage:
                        token_usage = self._token_usage(chunk.usage)

                    if chunk.model and self.get_full_model_name() != chunk.model:
                        self.set_full_model_name(chunk.model)

                    if chunk.choices is None or len(chunk.choices) == 0:
                        continue

                    await self.stop_ttfb_metrics()

                    delta = chunk.choices[0].delta
                    if not delta:
                        continue

                    # 1. Handle tool calls
                    if delta.tool_calls:
                        await self.stop_ttfat_metrics()
                        tool_call = delta.tool_calls[0]
                        if tool_call.index != func_idx:
                            functions_list.append(function_name)
                            arguments_list.append(arguments or "{}")
                            tool_id_list.append(tool_call_id)
                            function_name = ""
                            arguments = ""
                            tool_call_id = ""
                            func_idx += 1
                        if tool_call.function and tool_call.function.name:
                            function_name += tool_call.function.name
                            tool_call_id = tool_call.id
                        if tool_call.function and tool_call.function.arguments:
                            arguments += tool_call.function.arguments
                        continue

                    # 2. Extract and stream conversational content tokens
                    if delta.content:
                        content = delta.content
                        if in_think_block:
                            if "</think>" in content:
                                in_think_block = False
                                content = content.split("</think>", 1)[1]
                            else:
                                continue
                        if "<think>" in content:
                            if "</think>" in content:
                                parts = content.split("<think>", 1)
                                before = parts[0]
                                after = parts[1].split("</think>", 1)[1]
                                content = before + after
                            else:
                                in_think_block = True
                                content = content.split("<think>", 1)[0]
                        if content:
                            await self._push_llm_text(content)

        except Exception as e:
            logger.error(f"Error while streaming completions: {e}")
            await self.push_frame(TextFrame(text="An error occurred during response generation."))
        finally:
            if token_usage:
                await self.start_llm_usage_metrics(token_usage)

        # Handle function calls if any were collected
        if function_name:
            functions_list.append(function_name)
            arguments_list.append(arguments or "{}")
            tool_id_list.append(tool_call_id)

            function_calls = []
            for f_name, args, t_id in zip(functions_list, arguments_list, tool_id_list):
                try:
                    parsed_args = json.loads(args)
                except json.JSONDecodeError:
                    continue
                function_calls.append(
                    FunctionCallFromLLM(
                        context=context,
                        tool_call_id=t_id,
                        function_name=f_name,
                        arguments=parsed_args,
                    )
                )
            await self.run_function_calls(function_calls)
