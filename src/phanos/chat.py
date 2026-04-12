"""Core chat logic — manages conversation and streams responses via LLMProvider."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from phanos.providers import build_provider
from phanos.providers.base import ChatChunk  # noqa: F401 — re-exported for callers
from phanos.settings import Settings, get_settings
from phanos.config import (
    DELEGATE_TOOL_DEFINITION,
    FILESYSTEM_WRITE_KEYWORDS,
    SUBAGENT_SERVER_MAP,
    SUBAGENT_SYSTEM_PROMPT,
)
from phanos.logging_setup import summarize

logger = logging.getLogger("phanos.chat")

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
    """Manages a conversation with an LLM via the configured LLMProvider."""

    def __init__(self, system_prompt: str | None = None, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self._provider = build_provider(self._settings.chat, self._settings.api_keys)
        effective_prompt = system_prompt if system_prompt is not None else self._settings.chat.system_prompt
        self._messages: list[dict] = [{"role": "system", "content": effective_prompt}]
        self._browser_running = False  # Guard against multiple simultaneous browser sessions
        logger.debug(
            "Chat.__init__: provider=%s model=%s num_ctx=%s system_prompt_len=%d",
            self._settings.chat.provider,
            self._settings.chat.model,
            self._settings.chat.num_ctx,
            len(effective_prompt),
        )

    def reload_settings(self) -> None:
        """Re-read live settings and rebuild the provider."""
        prev_provider = self._settings.chat.provider
        prev_model = self._settings.chat.model
        self._settings = get_settings()
        self._provider = build_provider(self._settings.chat, self._settings.api_keys)
        if prev_provider != self._settings.chat.provider or prev_model != self._settings.chat.model:
            logger.info(
                "Chat.reload_settings: provider %s→%s, model %s→%s",
                prev_provider, self._settings.chat.provider,
                prev_model, self._settings.chat.model,
            )

    @property
    def messages(self) -> list[dict]:
        return self._messages

    def clear(self) -> None:
        """Reset conversation history, keeping the system prompt."""
        system = self._messages[0]
        self._messages = [system]

    def _last_user_text(self) -> str:
        """Return the plain text of the most recent user message, or ""."""
        for m in reversed(self._messages):
            if m.get("role") != "user":
                continue
            content = m.get("content", "")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("type") == "text":
                        return part.get("text", "")
            return ""
        return ""

    def _get_coordinator_tools(self, mcp_bridge: MCPBridge | None) -> list[dict]:
        """Get the tools for the coordinator agent.

        `delegate` is ALWAYS exposed — it's a synthetic tool that doesn't depend
        on MCP servers being connected, since sub-agents handle the real work.
        `get_current_time` is opportunistically added when the time MCP server
        is available.
        """
        tools = [DELEGATE_TOOL_DEFINITION]
        if mcp_bridge is not None and "get_current_time" in mcp_bridge._tools:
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
        logger.info("run_subagent: task=%r tool_categories=%s", task[:500], tool_categories)
        subagent = Chat(system_prompt=SUBAGENT_SYSTEM_PROMPT, settings=self._settings)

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
        logger.debug("run_subagent: discovered %d tools for categories=%s: %s",
                     len(tools), tool_categories, [t["function"]["name"] for t in tools])

        if not tools:
            missing = ", ".join(tool_categories)
            result = (
                f"[No tools available for categories: {missing}. "
                f"The required MCP servers may not be enabled in Settings → MCP Servers, "
                f"or may not have connected at startup. "
                f"Enable them and restart the server.]"
            )
            logger.warning("run_subagent: 0 tools for categories=%s — aborting", tool_categories)
            yield SubAgentDone(result=result)
            return

        subagent._messages.append({"role": "user", "content": task})

        params = {
            "model": self._settings.chat.model,
            "temperature": self._settings.chat.temperature,
            "top_p": self._settings.chat.top_p,
            "max_tokens": self._settings.chat.max_tokens,
            "num_ctx": self._settings.chat.num_ctx,
        }

        for iteration in range(self._settings.agent.max_tool_iterations):
            full_content = ""
            sa_thinking = ""
            sa_tool_calls: list[dict] = []

            logger.debug("run_subagent: iteration=%d n_messages=%d", iteration, len(subagent._messages))
            async for chunk in subagent._provider.stream_chat(
                messages=subagent._messages,
                tools=tools if tools else None,
                **params,
            ):
                if chunk.thinking:
                    sa_thinking += chunk.thinking
                    yield SubAgentThinking(content=chunk.thinking)

                if chunk.content:
                    full_content += chunk.content

                if chunk.tool_calls:
                    sa_tool_calls = chunk.tool_calls

            logger.info(
                "run_subagent iter=%d: content_len=%d thinking_len=%d tool_calls=%d",
                iteration, len(full_content), len(sa_thinking), len(sa_tool_calls),
            )
            if full_content:
                logger.debug("run_subagent iter=%d content=%r", iteration, full_content[:1500])
            if sa_thinking:
                logger.debug("run_subagent iter=%d thinking=%r", iteration, sa_thinking[:1500])

            if sa_tool_calls:
                # Build assistant message for sub-agent history
                tc_list = []
                for tc in sa_tool_calls:
                    tc_list.append({
                        "id": tc["id"], "type": "function",
                        "function": {"name": tc["name"], "arguments": tc.get("arguments", "")},
                    })
                subagent._messages.append({"role": "assistant", "content": full_content or None, "tool_calls": tc_list})

                # Execute each tool and yield progress
                for tc in sa_tool_calls:
                    args_raw = tc.get("arguments", "")
                    args = json.loads(args_raw) if isinstance(args_raw, str) and args_raw else (args_raw if isinstance(args_raw, dict) else {})

                    # Check approval for write tools
                    if approve_tool and _is_write_tool(tc["name"]):
                        req = ApprovalRequest(tool_call_id=tc["id"], name=tc["name"], arguments=args)
                        approved = await approve_tool(req)
                        if not approved:
                            result = "[Tool call denied by user]"
                            yield SubAgentToolCall(name=tc["name"], arguments=args, result=result)
                            subagent._messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
                            continue

                    logger.info("run_subagent tool: name=%s args=%s", tc["name"], summarize(args, max_chars=400))
                    result = await mcp_bridge.call_tool(tc["name"], args)
                    logger.debug("run_subagent tool_result: name=%s result=%r", tc["name"], str(result)[:600])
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
    ) -> AsyncGenerator[SubAgentDone, None]:
        """Deprecated shim — the WS handler now owns browser delegation via
        PersistentBrowser. Kept so any legacy caller gets a clean no-op."""
        yield SubAgentDone(result="[browser delegation handled by persistent panel]")

    async def send(
        self,
        user_message: str,
        mcp_bridge: MCPBridge | None = None,
        thinking: bool = False,
        approve_tool: Callable[[ApprovalRequest], Awaitable[bool]] | None = None,
        image_url: str | None = None,
    ) -> AsyncGenerator[ThinkingChunk | ContentChunk | ToolCall | SubAgentStart | ApprovalRequest | StreamDone | UsageInfo, None]:
        """Send a user message and yield chunks. Coordinator delegates to sub-agents."""
        logger.info(
            "send: user_message=%r len=%d image=%s thinking=%s n_messages=%d",
            user_message[:300], len(user_message),
            "yes" if image_url else "no",
            thinking, len(self._messages),
        )
        # Rebuild provider each turn so settings changes take effect without WS reconnect
        self._settings = get_settings()
        self._provider = build_provider(self._settings.chat, self._settings.api_keys)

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

        # Coordinator always gets `delegate` (synthetic, no MCP dependency)
        # plus `get_current_time` if the time server is connected.
        tools = self._get_coordinator_tools(mcp_bridge)

        params = {
            "model": self._settings.chat.model,
            "temperature": self._settings.chat.temperature,
            "top_p": self._settings.chat.top_p,
            "max_tokens": self._settings.chat.max_tokens,
            "num_ctx": self._settings.chat.num_ctx,
        }
        logger.debug(
            "send: provider=%s model=%s params=%s n_tools=%d",
            self._settings.chat.provider, self._settings.chat.model, params,
            len(tools) if tools else 0,
        )

        for iteration in range(self._settings.agent.max_tool_iterations):
            full_thinking = ""
            full_content = ""
            tool_calls_acc: list[dict] = []
            usage_acc: dict | None = None

            logger.debug("send iter=%d: streaming from provider", iteration)
            async for chunk in self._provider.stream_chat(
                messages=self._messages,
                tools=tools,
                **params,
            ):
                if chunk.thinking:
                    full_thinking += chunk.thinking
                    yield ThinkingChunk(content=chunk.thinking)

                if chunk.content:
                    full_content += chunk.content
                    yield ContentChunk(content=chunk.content)

                # Providers emit tool calls as a complete list in a single chunk
                if chunk.tool_calls:
                    tool_calls_acc = chunk.tool_calls

                if chunk.usage:
                    usage_acc = chunk.usage

            logger.info(
                "send iter=%d: content_len=%d thinking_len=%d tool_calls=%d usage=%s",
                iteration, len(full_content), len(full_thinking), len(tool_calls_acc),
                usage_acc or "<none>",
            )
            if full_content:
                logger.debug("send iter=%d content=%r", iteration, full_content[:2000])
            if full_thinking:
                logger.debug("send iter=%d thinking=%r", iteration, full_thinking[:2000])
            if tool_calls_acc:
                logger.debug("send iter=%d tool_calls=%s", iteration, summarize(tool_calls_acc, max_chars=1500))

            if tool_calls_acc and mcp_bridge:
                tc_list = []
                for tc in tool_calls_acc:
                    tc_list.append({
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": tc.get("arguments", "")},
                    })

                self._messages.append({"role": "assistant", "content": full_content or None, "tool_calls": tc_list})

                # Known delegation categories — if the model hallucinates a direct tool call
                # with one of these names (e.g. `browser(queries=...)`), rewrite it into a
                # delegate call so it still works.
                _known_cats = set(SUBAGENT_SERVER_MAP.keys()) | {"browser"}

                for tc in tool_calls_acc:
                    args_raw = tc.get("arguments", "")
                    args = json.loads(args_raw) if isinstance(args_raw, str) and args_raw else (args_raw if isinstance(args_raw, dict) else {})

                    rewritten_note = ""
                    if tc["name"] in _known_cats and tc["name"] != "delegate":
                        original_cat = tc["name"]
                        original_args_preview = summarize(args, max_chars=200)
                        queries = args.get("queries")
                        task_text = (
                            args.get("task")
                            or args.get("query")
                            or args.get("q")
                            or (queries[0] if isinstance(queries, list) and queries else "")
                            or self._last_user_text()
                            or json.dumps(args)
                        )
                        logger.warning(
                            "send: rewriting hallucinated category-as-tool call %r → delegate(task=%r, tools=[%r])",
                            original_cat, task_text[:200], original_cat,
                        )
                        rewritten_note = (
                            f"[note: your last tool call used the name {original_cat!r} with arguments "
                            f"{original_args_preview}, which is not a valid tool. "
                            f"Always call `delegate` with arguments "
                            f"{{\"task\": \"...\", \"tools\": [\"{original_cat}\"]}}. "
                            f"I routed your call through delegate automatically — "
                            f"the task I inferred was: {task_text!r}. "
                            f"Going forward, use delegate directly.]\n\n"
                        )
                        args = {"task": task_text, "tools": [original_cat]}
                        tc = {"id": tc["id"], "name": "delegate"}

                    # Handle delegate tool — spawn sub-agent with streaming progress
                    if tc["name"] == "delegate":
                        task_desc = args.get("task", "")
                        tool_cats = args.get("tools", [])
                        logger.info("send: delegate task=%r tools=%s", task_desc[:300], tool_cats)
                        yield SubAgentStart(task=task_desc, tools=tool_cats)

                        final_result = ""

                        if "browser" in tool_cats:
                            # Browser sub-agent: DON'T block — yield a marker and let app.py run it in background
                            logger.info("send: browser delegation — handing off to WS handler")
                            yield ToolCall(id=tc["id"], name="delegate_browser", arguments=args, result="[browser session started]")
                            tool_content = "[browser session started — user can continue chatting]"
                            if rewritten_note:
                                tool_content = rewritten_note + tool_content
                            self._messages.append({
                                "role": "tool",
                                "tool_call_id": tc["id"],
                                "content": tool_content,
                            })
                            continue
                        else:
                            async for progress in self.run_subagent(task_desc, tool_cats, mcp_bridge, approve_tool):
                                if isinstance(progress, SubAgentDone):
                                    final_result = progress.result
                                yield progress
                        logger.info("send: delegate finished, result_len=%d", len(final_result))

                        effective_result = (rewritten_note + final_result) if rewritten_note else final_result
                        yield ToolCall(id=tc["id"], name="delegate", arguments=args, result=effective_result)
                        self._messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": effective_result,
                        })
                        continue

                    # Handle get_current_time directly (no sub-agent needed)
                    logger.info("send: direct tool call name=%s args=%s", tc["name"], summarize(args, max_chars=300))
                    tool_call = ToolCall(id=tc["id"], name=tc["name"], arguments=args)
                    tool_call.result = await mcp_bridge.call_tool(tc["name"], args)
                    logger.debug("send: direct tool result name=%s result=%r", tc["name"], str(tool_call.result)[:600])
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
            if usage_acc:
                prompt_tokens = usage_acc["prompt_tokens"]
                completion_tokens = usage_acc["completion_tokens"]
                total_tokens = usage_acc["total_tokens"]
            else:
                # Fallback: estimate from serialised message history when the provider
                # did not report usage (e.g. some Ollama builds).
                prompt_tokens = len(str(self._messages)) // 4
                completion_tokens = len(full_content) // 4
                total_tokens = prompt_tokens + completion_tokens
            logger.info(
                "send: stream_done content_len=%d prompt_tokens=%d completion_tokens=%d total=%d",
                len(full_content), prompt_tokens, completion_tokens, total_tokens,
            )
            yield UsageInfo(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                context_window=self._settings.chat.num_ctx,
            )
            break

    def needs_compaction(self, prompt_tokens: int) -> bool:
        return prompt_tokens > self._settings.chat.num_ctx * self._settings.agent.compaction_threshold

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

        summary_messages = [{"role": "user", "content": f"Summarize this conversation concisely in 2-3 paragraphs:\n\n{conversation_text}"}]
        params = {
            "model": self._settings.chat.model,
            "temperature": self._settings.chat.temperature,
            "top_p": self._settings.chat.top_p,
            "max_tokens": self._settings.chat.max_tokens,
            "num_ctx": self._settings.chat.num_ctx,
        }

        summary_parts: list[str] = []
        async for chunk in self._provider.stream_chat(
            messages=summary_messages,
            tools=None,
            **params,
        ):
            if chunk.content:
                summary_parts.append(chunk.content)

        summary = "".join(summary_parts)
        tokens_saved = max(0, tokens_before - len(summary) // 4)
        self._messages = [system, {"role": "system", "content": f"[Previous conversation summary]\n{summary}"}, *recent_messages]
        return summary, tokens_saved
