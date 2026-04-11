"""LLMProvider protocol — all chat providers implement this."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ChatChunk:
    """One streaming chunk from the model."""
    content: str = ""
    thinking: str = ""
    tool_calls: list[dict] | None = None
    finish_reason: str | None = None
    usage: dict | None = None  # {"prompt_tokens": int, "completion_tokens": int, "total_tokens": int}


class LLMProvider(Protocol):
    name: str

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]: ...

    def supports_vision(self) -> bool: ...
    def supports_tools(self) -> bool: ...
