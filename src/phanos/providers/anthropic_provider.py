"""Anthropic Claude provider — translates OpenAI-format ↔ Anthropic format."""

from __future__ import annotations

import base64
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from phanos.providers.base import ChatChunk

logger = logging.getLogger("phanos.providers.anthropic")


def _decode_data_url(url: str) -> tuple[str, str]:
    # "data:image/jpeg;base64,xxxx" -> ("image/jpeg", "xxxx")
    header, data = url.split(",", 1)
    media_type = header.split(";")[0].removeprefix("data:")
    return media_type, data


def _translate_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    """Return (system_prompt, anthropic_messages)."""
    system_parts: list[str] = []
    out: list[dict] = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")

        if role == "system":
            if isinstance(content, str):
                system_parts.append(content)
            continue

        if role == "tool":
            out.append({
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id", ""),
                    "content": content if isinstance(content, str) else str(content),
                }],
            })
            continue

        if role == "assistant" and m.get("tool_calls"):
            blocks = []
            if isinstance(content, str) and content:
                blocks.append({"type": "text", "text": content})
            for tc in m["tool_calls"]:
                raw_args = tc["function"].get("arguments", {})
                if isinstance(raw_args, str):
                    try:
                        parsed = json.loads(raw_args) if raw_args else {}
                    except json.JSONDecodeError:
                        parsed = {}
                else:
                    parsed = raw_args or {}
                blocks.append({
                    "type": "tool_use",
                    "id": tc["id"],
                    "name": tc["function"]["name"],
                    "input": parsed,
                })
            out.append({"role": "assistant", "content": blocks})
            continue

        if isinstance(content, list):
            blocks = []
            for part in content:
                if part.get("type") == "text":
                    blocks.append({"type": "text", "text": part["text"]})
                elif part.get("type") == "image_url":
                    media_type, data = _decode_data_url(part["image_url"]["url"])
                    blocks.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": data,
                        },
                    })
            out.append({"role": role, "content": blocks})
        else:
            out.append({"role": role, "content": content})

    return "\n\n".join(system_parts), out


def _translate_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    out = []
    for t in tools:
        fn = t["function"]
        out.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return out


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str):
        from anthropic import AsyncAnthropic
        self._client = AsyncAnthropic(api_key=api_key or "none")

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
        system, anth_messages = _translate_messages(messages)
        anth_tools = _translate_tools(tools)

        kwargs: dict[str, Any] = {
            "model": params.get("model", "claude-opus-4-5"),
            "messages": anth_messages,
            "max_tokens": params.get("max_tokens", 4096),
            "temperature": params.get("temperature", 0.7),
        }
        if system:
            kwargs["system"] = system
        if anth_tools:
            kwargs["tools"] = anth_tools

        logger.debug(
            "anthropic stream_chat: model=%s n_messages=%d n_tools=%d has_system=%s max_tokens=%s",
            kwargs["model"], len(anth_messages), len(anth_tools) if anth_tools else 0,
            bool(system), kwargs.get("max_tokens"),
        )
        async with self._client.messages.stream(**kwargs) as stream:
            current_tool: dict | None = None
            async for event in stream:
                etype = getattr(event, "type", None)
                if etype == "content_block_delta":
                    delta = event.delta
                    if getattr(delta, "type", None) == "text_delta":
                        yield ChatChunk(content=delta.text)
                    elif getattr(delta, "type", None) == "input_json_delta":
                        if current_tool is not None:
                            current_tool["arguments"] += delta.partial_json
                elif etype == "content_block_start":
                    block = event.content_block
                    if getattr(block, "type", None) == "tool_use":
                        current_tool = {
                            "id": block.id,
                            "name": block.name,
                            "arguments": "",
                        }
                elif etype == "content_block_stop":
                    if current_tool is not None:
                        yield ChatChunk(tool_calls=[current_tool])
                        current_tool = None
                elif etype == "message_delta":
                    # Usage is reported on the message_delta event
                    usage = getattr(event, "usage", None)
                    if usage is not None:
                        input_tokens = getattr(usage, "input_tokens", 0) or 0
                        output_tokens = getattr(usage, "output_tokens", 0) or 0
                        yield ChatChunk(usage={
                            "prompt_tokens": input_tokens,
                            "completion_tokens": output_tokens,
                            "total_tokens": input_tokens + output_tokens,
                        })
                elif etype == "message_stop":
                    yield ChatChunk(finish_reason="stop")
