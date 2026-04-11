"""Core chat logic — manages conversation and streams responses from Ollama."""

from __future__ import annotations

import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from openai import AsyncOpenAI

from phanos.config import (
    COMPACTION_THRESHOLD,
    CONTEXT_WINDOW_SIZE,
    DEFAULT_SYSTEM_PROMPT,
    DELEGATE_TOOL_DEFINITION,
    FILESYSTEM_WRITE_KEYWORDS,
    MAX_TOOL_ITERATIONS,
    NUM_CTX,
    MODEL_NAME,
    OLLAMA_BASE_URL,
    SUBAGENT_SERVER_MAP,
    SUBAGENT_SYSTEM_PROMPT,
)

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
class SubAgentStart:
    """Signals that a sub-agent is starting work."""
    task: str
    tools: list[str]


@dataclass
class SubAgentThinking:
    """A chunk of sub-agent reasoning."""
    content: str


@dataclass
class SubAgentToolCall:
    """A tool call made by the sub-agent."""
    name: str
    arguments: dict
    result: str


@dataclass
class SubAgentDone:
    """Sub-agent finished with a result."""
    result: str


@dataclass
class SubAgentScreenshot:
    """A screenshot from the browser sub-agent."""
    image: str      # URL path to saved screenshot
    action: str     # what happened
    thinking: str   # model's evaluation/planning
    step: int       # step number
    url: str        # current page URL
    duration: float = 0.0  # step duration in seconds


@dataclass
class SubAgentBrowserLog:
    """A real-time log line from the browser sub-agent."""
    message: str
    level: str  # "info", "warning", "error"


@dataclass
class SubAgentBrowserFrame:
    """A live screencast frame from the browser."""
    data: str       # base64 JPEG
    timestamp: float


@dataclass
class ApprovalRequest:
    """Request for user approval before executing a tool."""
    tool_call_id: str
    name: str
    arguments: dict


@dataclass
class StreamDone:
    """Signals the end of a complete response."""
    pass


@dataclass
class UsageInfo:
    """Token usage information from the model."""
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    context_window: int


# Tool names containing these patterns require approval before execution
_WRITE_PATTERNS = {
    "write", "create", "delete", "remove", "move", "rename", "edit", "modify", "mkdir", "copy",
    "push", "commit", "add", "reset", "checkout", "clone", "init", "fork", "update",
    "post", "reply", "evaluate",
}


def _is_write_tool(tool_name: str) -> bool:
    """Check if a tool name suggests a write/destructive operation."""
    name_lower = tool_name.lower()
    return any(p in name_lower for p in _WRITE_PATTERNS)


class Chat:
    """Manages a conversation with a local LLM via Ollama's OpenAI-compatible API."""

    def __init__(self, system_prompt: str = DEFAULT_SYSTEM_PROMPT) -> None:
        self._client = AsyncOpenAI(base_url=OLLAMA_BASE_URL, api_key="ollama")
        self._messages: list[dict] = [{"role": "system", "content": system_prompt}]
        self.active_browser_stream = None  # Set by run_browser_subagent for input forwarding
        self._browser_running = False  # Guard against multiple simultaneous browser sessions

    @property
    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        """Reset conversation history, keeping the system prompt."""
        system = self._messages[0]
        self._messages = [system]

    def _get_coordinator_tools(self, mcp_bridge: MCPBridge) -> list[dict]:
        """Get the tools for the coordinator agent — just delegate + get_current_time."""
        tools = [DELEGATE_TOOL_DEFINITION]
        # Add get_current_time directly (trivial, no need for sub-agent)
        if "get_current_time" in mcp_bridge._tools:
            _, tool = mcp_bridge._tools["get_current_time"]
            tools.append({
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            })
        return tools

    async def run_subagent(
        self,
        task: str,
        tool_categories: list[str],
        mcp_bridge: MCPBridge,
        approve_tool: Callable[[ApprovalRequest], Awaitable[bool]] | None = None,
    ) -> AsyncGenerator[SubAgentThinking | SubAgentToolCall | SubAgentDone, None]:
        """Run a sub-agent with fresh context. Yields progress events."""
        subagent = Chat(system_prompt=SUBAGENT_SYSTEM_PROMPT)

        # Dynamically discover tools from MCP servers mapped to requested categories
        tools = []
        seen: set[str] = set()
        for cat in tool_categories:
            for server_name in SUBAGENT_SERVER_MAP.get(cat, []):
                for tool_name, tool in mcp_bridge.get_tools_by_server(server_name):
                    if tool_name in seen:
                        continue
                    # For read-only filesystem category, skip write tools
                    if cat == "filesystem" and any(
                        kw in tool_name.lower() for kw in FILESYSTEM_WRITE_KEYWORDS
                    ):
                        continue
                    seen.add(tool_name)
                    tools.append({
                        "type": "function",
                        "function": {
                            "name": tool.name,
                            "description": tool.description or "",
                            "parameters": tool.inputSchema,
                        },
                    })

        subagent._messages.append({"role": "user", "content": task})

        for _ in range(MAX_TOOL_ITERATIONS):
            # Stream so we can capture thinking tokens
            kwargs: dict = {
                "model": MODEL_NAME,
                "messages": subagent._messages,
                "stream": True,
                "extra_body": {"num_ctx": NUM_CTX},
            }
            if tools:
                kwargs["tools"] = tools

            stream = await subagent._client.chat.completions.create(**kwargs)

            full_content = ""
            sa_tool_calls: dict[int, dict] = {}

            async for chunk in stream:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta

                # Stream thinking tokens
                reasoning = None
                if hasattr(delta, "model_extra") and delta.model_extra:
                    reasoning = delta.model_extra.get("reasoning")
                if reasoning:
                    yield SubAgentThinking(content=reasoning)

                if delta.content:
                    full_content += delta.content

                # Accumulate tool calls
                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        if idx not in sa_tool_calls:
                            sa_tool_calls[idx] = {"id": tc_delta.id or "", "name": "", "arguments_str": ""}
                        if tc_delta.id:
                            sa_tool_calls[idx]["id"] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                sa_tool_calls[idx]["name"] = tc_delta.function.name
                            if tc_delta.function.arguments:
                                sa_tool_calls[idx]["arguments_str"] += tc_delta.function.arguments

            if sa_tool_calls:
                # Build assistant message for sub-agent history
                tc_list = []
                for idx in sorted(sa_tool_calls.keys()):
                    tc = sa_tool_calls[idx]
                    tc_list.append({
                        "id": tc["id"], "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments_str"]},
                    })
                subagent._messages.append({"role": "assistant", "content": full_content or None, "tool_calls": tc_list})

                # Execute each tool and yield progress
                for idx in sorted(sa_tool_calls.keys()):
                    tc = sa_tool_calls[idx]
                    args = json.loads(tc["arguments_str"]) if tc["arguments_str"] else {}

                    # Check approval for write tools
                    if approve_tool and _is_write_tool(tc["name"]):
                        req = ApprovalRequest(tool_call_id=tc["id"], name=tc["name"], arguments=args)
                        approved = await approve_tool(req)
                        if not approved:
                            result = "[Tool call denied by user]"
                            yield SubAgentToolCall(name=tc["name"], arguments=args, result=result)
                            subagent._messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
                            continue

                    result = await mcp_bridge.call_tool(tc["name"], args)
                    yield SubAgentToolCall(name=tc["name"], arguments=args, result=result)
                    subagent._messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
                continue

            # No tool calls — sub-agent is done
            yield SubAgentDone(result=full_content)
            return

        yield SubAgentDone(result="[Sub-agent reached max iterations without completing]")

    async def run_browser_subagent(
        self,
        task: str,
    ) -> AsyncGenerator[SubAgentScreenshot | SubAgentBrowserLog | SubAgentBrowserFrame | SubAgentDone, None]:
        """Run a browser automation sub-agent with live streaming."""
        if self._browser_running:
            yield SubAgentDone(result="A browser session is already running. Please wait for it to finish.")
            return

        self._browser_running = True
        try:
            from phanos.browser_agent import (
                run_browser_task, BrowserStep, BrowserLog,
                BrowserLiveFrame, BrowserStreamReady, BrowserDone,
            )

            async for event in run_browser_task(task=task, headless=True):
                if isinstance(event, BrowserStreamReady):
                    self.active_browser_stream = event.stream
                elif isinstance(event, BrowserLiveFrame):
                    yield SubAgentBrowserFrame(data=event.data, timestamp=event.timestamp)
                elif isinstance(event, BrowserStep):
                    yield SubAgentScreenshot(
                        image=event.screenshot,
                        action=event.action,
                        thinking=event.thinking,
                        step=event.step,
                        url=event.url,
                        duration=event.duration,
                    )
                elif isinstance(event, BrowserLog):
                    yield SubAgentBrowserLog(message=event.message, level=event.level)
                elif isinstance(event, BrowserDone):
                    self.active_browser_stream = None
                    yield SubAgentDone(result=event.result)
        finally:
            self._browser_running = False
            self.active_browser_stream = None

    async def send(
        self,
        user_message: str,
        mcp_bridge: MCPBridge | None = None,
        thinking: bool = False,
        approve_tool: Callable[[ApprovalRequest], Awaitable[bool]] | None = None,
        image_url: str | None = None,
    ) -> AsyncGenerator[ThinkingChunk | ContentChunk | ToolCall | SubAgentStart | ApprovalRequest | StreamDone | UsageInfo, None]:
        """Send a user message and yield chunks. Coordinator delegates to sub-agents."""
        if image_url:
            # Multimodal message with image
            self._messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": user_message},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            })
        else:
            self._messages.append({"role": "user", "content": user_message})

        # Coordinator gets only delegate + get_current_time (1-2 tools)
        tools = self._get_coordinator_tools(mcp_bridge) if mcp_bridge and mcp_bridge.has_tools else None

        for _ in range(MAX_TOOL_ITERATIONS):
            kwargs: dict = {
                "model": MODEL_NAME,
                "messages": self._messages,
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if tools:
                kwargs["tools"] = tools
            extra_body: dict = {"num_ctx": NUM_CTX}
            # Coordinator should NOT use deep thinking — it just picks tools and delegates.
            # Thinking wastes 5+ minutes on simple routing decisions.
            # Sub-agents handle the actual reasoning.
            kwargs["extra_body"] = extra_body

            stream = await self._client.chat.completions.create(**kwargs)

            full_thinking = ""
            full_content = ""
            tool_calls_acc: dict[int, dict] = {}
            last_usage = None

            async for chunk in stream:
                if chunk.usage:
                    last_usage = chunk.usage
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta

                reasoning = None
                if hasattr(delta, "model_extra") and delta.model_extra:
                    reasoning = delta.model_extra.get("reasoning")

                if reasoning:
                    full_thinking += reasoning
                    yield ThinkingChunk(content=reasoning)

                if delta.content:
                    full_content += delta.content
                    yield ContentChunk(content=delta.content)

                if delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        if idx not in tool_calls_acc:
                            tool_calls_acc[idx] = {"id": tc_delta.id or "", "name": "", "arguments_str": ""}
                        if tc_delta.id:
                            tool_calls_acc[idx]["id"] = tc_delta.id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                tool_calls_acc[idx]["name"] = tc_delta.function.name
                            if tc_delta.function.arguments:
                                tool_calls_acc[idx]["arguments_str"] += tc_delta.function.arguments

            if tool_calls_acc and mcp_bridge:
                tc_list = []
                for idx in sorted(tool_calls_acc.keys()):
                    tc = tool_calls_acc[idx]
                    tc_list.append({
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments_str"]},
                    })

                self._messages.append({"role": "assistant", "content": full_content or None, "tool_calls": tc_list})

                for idx in sorted(tool_calls_acc.keys()):
                    tc = tool_calls_acc[idx]
                    args_str = tc["arguments_str"]
                    args = json.loads(args_str) if args_str else {}

                    # Handle delegate tool — spawn sub-agent with streaming progress
                    if tc["name"] == "delegate":
                        task_desc = args.get("task", "")
                        tool_cats = args.get("tools", [])
                        yield SubAgentStart(task=task_desc, tools=tool_cats)

                        final_result = ""

                        if "browser" in tool_cats:
                            # Browser sub-agent: DON'T block — yield a marker and let app.py run it in background
                            yield ToolCall(id=tc["id"], name="delegate_browser", arguments=args, result="[browser session started]")
                            self._messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": "[browser session started — user can continue chatting]",
                            })
                            continue
                        else:
                            async for progress in self.run_subagent(task_desc, tool_cats, mcp_bridge, approve_tool):
                                if isinstance(progress, SubAgentDone):
                                    final_result = progress.result
                                yield progress

                        yield ToolCall(id=tc["id"], name="delegate", arguments=args, result=final_result)
                        self._messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": final_result,
                        })
                        continue

                    # Handle get_current_time directly (no sub-agent needed)
                    tool_call = ToolCall(id=tc["id"], name=tc["name"], arguments=args)
                    tool_call.result = await mcp_bridge.call_tool(tc["name"], args)
                    yield tool_call
                    self._messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": tool_call.result,
                    })

                continue

            # No tool calls — final response
            self._messages.append({"role": "assistant", "content": full_content})
            yield StreamDone()
            if last_usage:
                yield UsageInfo(
                    prompt_tokens=last_usage.prompt_tokens,
                    completion_tokens=last_usage.completion_tokens,
                    total_tokens=last_usage.total_tokens,
                    context_window=CONTEXT_WINDOW_SIZE,
                )
            break

    def needs_compaction(self, prompt_tokens: int) -> bool:
        return prompt_tokens > CONTEXT_WINDOW_SIZE * COMPACTION_THRESHOLD

    async def compact(self) -> tuple[str, int]:
        """Summarize old messages to free context."""
        keep_recent = 8
        system = self._messages[0]
        if len(self._messages) <= keep_recent + 1:
            return "", 0

        old_messages = self._messages[1:-keep_recent]
        recent_messages = self._messages[-keep_recent:]
        old_text = json.dumps(old_messages)
        tokens_before = len(old_text) // 4

        def _extract_text(content) -> str:
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(p.get("text", "") for p in content if p.get("type") == "text")
            return ""

        conversation_text = "\n".join(
            f"{m.get('role', 'unknown')}: {_extract_text(m.get('content', ''))}"
            for m in old_messages if m.get("content")
        )

        summary_response = await self._client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "user", "content": f"Summarize this conversation concisely in 2-3 paragraphs:\n\n{conversation_text}"}],
            stream=False,
        )

        summary = summary_response.choices[0].message.content or ""
        tokens_saved = max(0, tokens_before - len(summary) // 4)
        self._messages = [system, {"role": "system", "content": f"[Previous conversation summary]\n{summary}"}, *recent_messages]
        return summary, tokens_saved
