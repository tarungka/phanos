"""Core chat logic — manages conversation and streams responses from Ollama."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

from phanos.config import DEFAULT_SYSTEM_PROMPT, MAX_TOOL_ITERATIONS, MODEL_NAME, OLLAMA_BASE_URL

if TYPE_CHECKING:
    from phanos.mcp_bridge import MCPBridge


@dataclass
class ThinkingChunk:
    """A chunk of the model's reasoning/thinking."""
    content: str


@dataclass
class ContentChunk:
    """A chunk of the model's response content."""
    content: str


@dataclass
class ToolCall:
    """A tool call made by the model."""
    id: str
    name: str
    arguments: dict
    result: str = ""


@dataclass
class StreamDone:
    """Signals the end of a complete response."""
    pass


class Chat:
    """Manages a conversation with a local LLM via Ollama's OpenAI-compatible API."""

    def __init__(self, system_prompt: str = DEFAULT_SYSTEM_PROMPT) -> None:
        self._client = AsyncOpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama")
        self._messages: list[dict] = [{"role": "system", "content": system_prompt}]

    @property
    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        """Reset conversation history, keeping the system prompt."""
        system = self._messages[0]
        self._messages = [system]

    async def send(
        self,
        user_message: str,
        mcp_bridge: MCPBridge | None = None,
        thinking: bool = False,
    ) -> AsyncGenerator[ThinkingChunk | ContentChunk | ToolCall | StreamDone, None]:
        """Send a user message and yield thinking chunks, content chunks, tool calls, and done signal.

        Always streams. Handles thinking, content, and tool calls in a unified loop.
        """
        self._messages.append({"role": "user", "content": user_message})

        tools = mcp_bridge.get_openai_tools() if mcp_bridge and mcp_bridge.has_tools else None

        for _ in range(MAX_TOOL_ITERATIONS):
            # Build request kwargs
            kwargs: dict = {
                "model": MODEL_NAME,
                "messages": self._messages,
                "stream": True,
            }
            if tools:
                kwargs["tools"] = tools
            if thinking:
                kwargs["extra_body"] = {"reasoning_effort": "high"}

            stream = await self._client.chat.completions.create(**kwargs)

            # Accumulate the full response from the stream
            full_thinking = ""
            full_content = ""
            tool_calls_acc: dict[int, dict] = {}  # index -> {id, name, arguments_str}

            async for chunk in stream:
                delta = chunk.choices[0].delta

                # Check for reasoning/thinking tokens (non-standard Ollama field)
                reasoning = None
                if hasattr(delta, "model_extra") and delta.model_extra:
                    reasoning = delta.model_extra.get("reasoning")

                if reasoning:
                    full_thinking += reasoning
                    yield ThinkingChunk(content=reasoning)

                if delta.content:
                    full_content += delta.content
                    yield ContentChunk(content=delta.content)

                # Accumulate tool calls from streaming deltas
                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        if idx not in tool_calls_acc:
                            tool_calls_acc[idx] = {
                                "id": tc_delta.id or "",
                                "name": "",
                                "arguments_str": "",
                            }
                        if tc_delta.id:
                            tool_calls_acc[idx]["id"] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                tool_calls_acc[idx]["name"] = tc_delta.function.name
                            if tc_delta.function.arguments:
                                tool_calls_acc[idx]["arguments_str"] += tc_delta.function.arguments

            # Stream ended — process accumulated results

            if tool_calls_acc and mcp_bridge:
                # Build assistant message with tool calls for history
                tc_list = []
                for idx in sorted(tool_calls_acc.keys()):
                    tc = tool_calls_acc[idx]
                    tc_list.append({
                        "id": tc["id"],
                        "type": "function",
                        "function": {
                            "name": tc["name"],
                            "arguments": tc["arguments_str"],
                        },
                    })

                assistant_msg: dict = {"role": "assistant", "content": full_content or None, "tool_calls": tc_list}
                self._messages.append(assistant_msg)

                # Execute each tool call
                for idx in sorted(tool_calls_acc.keys()):
                    tc = tool_calls_acc[idx]
                    args_str = tc["arguments_str"]
                    args = json.loads(args_str) if args_str else {}
                    tool_call = ToolCall(id=tc["id"], name=tc["name"], arguments=args)
                    tool_call.result = await mcp_bridge.call_tool(tc["name"], args)
                    yield tool_call

                    self._messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_call.result,
                    })

                # Continue loop — model will process tool results
                continue

            # No tool calls — final response complete
            self._messages.append({"role": "assistant", "content": full_content})
            yield StreamDone()
            break
