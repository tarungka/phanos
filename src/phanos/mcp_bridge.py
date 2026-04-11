"""MCP client manager — connects to MCP servers and bridges tools to OpenAI format."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client


logger = logging.getLogger(__name__)

# Anchored to the project root so the bridge finds the config no matter where
# the server was launched from (frontend/ vs project root, etc).
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_CONFIG_PATH = _PROJECT_ROOT / "mcp_servers.json"


class MCPBridge:
    """Manages connections to MCP servers and converts tools to OpenAI function-calling format."""

    def __init__(self) -> None:
        # server_name -> (session, read/write context managers that must stay alive)
        self._sessions: dict[str, ClientSession] = {}
        self._contexts: list[Any] = []  # keep context managers alive
        self._tools: dict[str, tuple[str, types.Tool]] = {}  # tool_name -> (server_name, Tool)

    async def connect(self, config_path: Path = DEFAULT_CONFIG_PATH, enabled: set[str] | None = None) -> None:
        """Read MCP server config and connect to each server.

        Args:
            config_path: Path to mcp_servers.json.
            enabled: If provided, only servers whose names are in this set are connected.
        """
        if not config_path.exists():
            logger.info("No MCP server config found at %s — running without tools.", config_path)
            return

        config = json.loads(config_path.read_text())
        servers = config.get("mcpServers", {})

        connected = 0
        for name, server_conf in servers.items():
            if enabled is not None and name not in enabled:
                logger.info("MCP: skipping server '%s' (not in enabled list)", name)
                continue
            try:
                await self._connect_stdio(name, server_conf)
                connected += 1
            except Exception:
                logger.exception("Failed to connect to MCP server '%s'", name)

        logger.info(
            "MCP: connected %d/%d servers, discovered %d tools",
            connected, len(servers), len(self._tools),
        )

    async def _connect_stdio(self, name: str, conf: dict) -> None:
        """Connect to a stdio-based MCP server."""
        params = StdioServerParameters(
            command=conf["command"],
            args=conf.get("args", []),
            env=conf.get("env"),
        )

        # We need to keep the context managers alive for the lifetime of the bridge.
        # Use __aenter__ manually so we can clean up in disconnect().
        transport_cm = stdio_client(params)
        read, write = await transport_cm.__aenter__()
        self._contexts.append(transport_cm)

        session_cm = ClientSession(read, write)
        session = await session_cm.__aenter__()
        self._contexts.append(session_cm)

        await session.initialize()
        self._sessions[name] = session

        # Discover tools
        tools_result = await session.list_tools()
        for tool in tools_result.tools:
            self._tools[tool.name] = (name, tool)
            logger.info("Discovered tool '%s' from server '%s'", tool.name, name)

    def get_openai_tools(self) -> list[dict]:
        """Convert all MCP tools to OpenAI function-calling format."""
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or "",
                    "parameters": tool.inputSchema,
                },
            }
            for _, tool in self._tools.values()
        ]

    def tool_names(self) -> list[str]:
        """Return names of all available tools."""
        return list(self._tools.keys())

    def get_tools_by_server(self, server_name: str) -> list[tuple[str, types.Tool]]:
        """Return all tools discovered from a specific MCP server."""
        return [
            (name, tool)
            for name, (srv, tool) in self._tools.items()
            if srv == server_name
        ]

    def connected_servers(self) -> set[str]:
        """Return the set of server names that connected successfully."""
        return set(self._sessions.keys())


    async def call_tool(self, name: str, arguments: dict) -> str:
        """Dispatch a tool call to the correct MCP server and return the text result."""
        if name not in self._tools:
            logger.warning(
                "call_tool: unknown tool %r (available=%d, known_names=%s)",
                name, len(self._tools), list(self._tools.keys())[:20],
            )
            return f"Error: unknown tool '{name}'"

        server_name, _ = self._tools[name]
        session = self._sessions[server_name]

        try:
            args_preview = json.dumps(arguments, default=str)[:400]
        except Exception:
            args_preview = repr(arguments)[:400]
        logger.info("call_tool: name=%s server=%s args=%s", name, server_name, args_preview)

        try:
            result = await session.call_tool(name, arguments=arguments)
        except Exception as e:
            logger.exception("call_tool: %s on %s raised: %s", name, server_name, e)
            return f"Error calling tool '{name}': {e}"

        # Extract text from content blocks
        parts = []
        for block in result.content:
            if isinstance(block, types.TextContent):
                parts.append(block.text)
            else:
                parts.append(str(block))
        text = "\n".join(parts)
        logger.debug("call_tool: name=%s result=%r", name, text[:800])
        return text

    async def disconnect(self) -> None:
        """Shut down all MCP sessions and transports."""
        for ctx in reversed(self._contexts):
            try:
                await ctx.__aexit__(None, None, None)
            except Exception:
                logger.exception("Error closing MCP context")
        self._contexts.clear()
        self._sessions.clear()
        self._tools.clear()

    async def reconnect(self, enabled: set[str]) -> None:
        """Disconnect all servers then reconnect with the given enabled set."""
        await self.disconnect()
        await self.connect(enabled=enabled)

    @property
    def has_tools(self) -> bool:
        return len(self._tools) > 0

    @property
    def server_count(self) -> int:
        return len(self._sessions)
