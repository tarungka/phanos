"""OpenAI-compatible provider — powers both OpenAI and Ollama."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from phanos.providers.base import ChatChunk

logger = logging.getLogger("phanos.providers.openai_compat")


class OpenAICompatProvider:
    def __init__(self, name: str, base_url: str, api_key: str):
        self.name = name
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key or "none")

    def supports_vision(self) -> bool:
        return True

    def supports_tools(self) -> bool:
        return True

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]:
        kwargs: dict[str, Any] = {
            "model": params.get("model"),
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": params.get("temperature", 0.7),
            "top_p": params.get("top_p", 1.0),
        }
        if params.get("max_tokens"):
            kwargs["max_tokens"] = params["max_tokens"]
        if tools:
            kwargs["tools"] = tools
        if self.name == "ollama" and params.get("num_ctx"):
            kwargs["extra_body"] = {"options": {"num_ctx": params["num_ctx"]}}

        logger.debug(
            "%s stream_chat: model=%s n_messages=%d n_tools=%d temperature=%s top_p=%s max_tokens=%s",
            self.name, kwargs["model"], len(messages),
            len(tools) if tools else 0,
            kwargs.get("temperature"), kwargs.get("top_p"), kwargs.get("max_tokens"),
        )
        try:
            stream = await self._client.chat.completions.create(**kwargs)
        except Exception as e:
            logger.exception("%s stream_chat: provider call failed: %s", self.name, e)
            raise

        # Runaway-reasoning guard: some Ollama builds emit reasoning tokens on
        # delta.model_extra["reasoning"] that don't count against max_tokens, so
        # the stream can generate prose indefinitely. Cap the total reasoning
        # characters we'll emit per turn at ~16 KB (~4k tokens).
        _reasoning_cap_chars = 16000
        reasoning_chars_seen = 0

        pending_tool_calls: dict[int, dict] = {}
        async for chunk in stream:
            # Usage-only frame (no choices) — emitted as the final chunk when include_usage=True
            if not chunk.choices:
                if chunk.usage is not None:
                    logger.info(
                        "%s usage: prompt=%d completion=%d total=%d",
                        self.name, chunk.usage.prompt_tokens,
                        chunk.usage.completion_tokens, chunk.usage.total_tokens,
                    )
                    yield ChatChunk(usage={
                        "prompt_tokens": chunk.usage.prompt_tokens,
                        "completion_tokens": chunk.usage.completion_tokens,
                        "total_tokens": chunk.usage.total_tokens,
                    })
                continue

            delta = chunk.choices[0].delta
            finish = chunk.choices[0].finish_reason

            # Ollama / DeepSeek-style reasoning lives on delta.model_extra["reasoning"]
            reasoning = None
            if hasattr(delta, "model_extra") and delta.model_extra:
                reasoning = delta.model_extra.get("reasoning")
            if reasoning:
                reasoning_chars_seen += len(reasoning)
                if reasoning_chars_seen > _reasoning_cap_chars:
                    logger.warning(
                        "%s stream_chat: reasoning cap hit at %d chars, truncating",
                        self.name, reasoning_chars_seen,
                    )
                    yield ChatChunk(
                        thinking="\n\n[reasoning truncated — cap reached]",
                        finish_reason="length",
                    )
                    return
                yield ChatChunk(thinking=reasoning)

            if delta.content:
                yield ChatChunk(content=delta.content)

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in pending_tool_calls:
                        pending_tool_calls[idx] = {
                            "id": tc.id or "",
                            "name": "",
                            "arguments": "",
                        }
                    if tc.function.name:
                        pending_tool_calls[idx]["name"] += tc.function.name
                    if tc.function.arguments:
                        pending_tool_calls[idx]["arguments"] += tc.function.arguments

            if finish:
                if pending_tool_calls:
                    yield ChatChunk(
                        tool_calls=list(pending_tool_calls.values()),
                        finish_reason=finish,
                    )
                else:
                    yield ChatChunk(finish_reason=finish)
