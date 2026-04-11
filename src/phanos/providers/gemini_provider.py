"""Google Gemini provider."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from phanos.providers.base import ChatChunk

logger = logging.getLogger("phanos.providers.gemini")


def _translate_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    system_parts: list[str] = []
    contents: list[dict] = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")
        if role == "system":
            if isinstance(content, str):
                system_parts.append(content)
            continue
        if role == "tool":
            contents.append({
                "role": "user",
                "parts": [{
                    "function_response": {
                        "name": m.get("name", "tool"),
                        "response": {"result": content},
                    }
                }],
            })
            continue

        mapped_role = "model" if role == "assistant" else "user"
        if isinstance(content, list):
            parts = []
            for p in content:
                if p.get("type") == "text":
                    parts.append({"text": p["text"]})
                elif p.get("type") == "image_url":
                    url = p["image_url"]["url"]
                    header, data = url.split(",", 1)
                    mime = header.split(";")[0].removeprefix("data:")
                    parts.append({
                        "inline_data": {"mime_type": mime, "data": data}
                    })
            contents.append({"role": mapped_role, "parts": parts})
        else:
            contents.append({"role": mapped_role, "parts": [{"text": content}]})
    return "\n\n".join(system_parts), contents


def _translate_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    decls = []
    for t in tools:
        fn = t["function"]
        decls.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return [{"function_declarations": decls}]


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str):
        from google import genai
        self._client = genai.Client(api_key=api_key or "none")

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
        system, contents = _translate_messages(messages)
        gem_tools = _translate_tools(tools)

        config: dict[str, Any] = {
            "temperature": params.get("temperature", 0.7),
            "top_p": params.get("top_p", 1.0),
            "max_output_tokens": params.get("max_tokens", 4096),
        }
        if system:
            config["system_instruction"] = system
        if gem_tools:
            config["tools"] = gem_tools

        model_name = params.get("model", "gemini-2.0-flash")
        logger.debug(
            "gemini stream_chat: model=%s n_contents=%d has_system=%s has_tools=%s",
            model_name, len(contents), bool(system), bool(gem_tools),
        )
        try:
            stream = await self._client.aio.models.generate_content_stream(
                model=model_name,
                contents=contents,
                config=config,
            )
        except Exception as e:
            logger.exception("gemini stream_chat: provider call failed: %s", e)
            raise
        async for event in stream:
            if event.text:
                yield ChatChunk(content=event.text)
            if getattr(event, "candidates", None):
                for cand in event.candidates:
                    for part in getattr(cand.content, "parts", []) or []:
                        fc = getattr(part, "function_call", None)
                        if fc:
                            yield ChatChunk(tool_calls=[{
                                "id": fc.name,
                                "name": fc.name,
                                "arguments": json.dumps(dict(fc.args or {})),
                            }])
            # usage_metadata appears on the final chunk
            usage_meta = getattr(event, "usage_metadata", None)
            if usage_meta is not None:
                prompt_tokens = getattr(usage_meta, "prompt_token_count", 0) or 0
                completion_tokens = getattr(usage_meta, "candidates_token_count", 0) or 0
                yield ChatChunk(usage={
                    "prompt_tokens": prompt_tokens,
                    "completion_tokens": completion_tokens,
                    "total_tokens": prompt_tokens + completion_tokens,
                })
        yield ChatChunk(finish_reason="stop")
