"""Rich terminal chat interface for Phanos."""

import asyncio
import json

from rich.console import Console
from rich.panel import Panel
from rich.theme import Theme

from phanos.logging_setup import setup_logging
setup_logging()

from phanos.chat import Chat, ToolCall
from phanos.mcp_bridge import MCPBridge

theme = Theme({
    "user": "bold cyan",
    "assistant": "bold green",
    "tool": "bold yellow",
    "info": "dim",
    "error": "bold red",
})

console = Console(theme=theme)


async def main() -> None:
    chat = Chat()
    bridge = MCPBridge()

    # Try to connect to MCP servers
    await bridge.connect()
    if bridge.has_tools:
        console.print(
            f"[info]Connected to {bridge.server_count} MCP server(s) "
            f"with {len(bridge.tool_names())} tool(s)[/info]"
        )

    console.print("[info]Phanos — local LLM chatbot (powered by Gemma4:26B via Ollama)[/info]")
    console.print("[info]Commands: /quit, /exit, /clear, /tools[/info]\n")

    try:
        while True:
            try:
                user_input = console.input("[user]You:[/user] ").strip()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[info]Goodbye![/info]")
                break

            if not user_input:
                continue

            if user_input in ("/quit", "/exit"):
                console.print("[info]Goodbye![/info]")
                break

            if user_input == "/clear":
                chat.clear()
                console.print("[info]Conversation cleared.[/info]\n")
                continue

            if user_input == "/tools":
                names = bridge.tool_names()
                if names:
                    console.print("[info]Available tools:[/info]")
                    for name in names:
                        console.print(f"  [tool]{name}[/tool]")
                else:
                    console.print("[info]No MCP tools available.[/info]")
                console.print()
                continue

            try:
                if bridge.has_tools:
                    # Use tool-calling mode (non-streaming)
                    async for item in chat.send(user_input, mcp_bridge=bridge):
                        if isinstance(item, ToolCall):
                            args_str = json.dumps(item.arguments, indent=2)
                            console.print(Panel(
                                f"[tool]Tool:[/tool] {item.name}\n"
                                f"[info]Args:[/info] {args_str}\n"
                                f"[info]Result:[/info] {item.result[:500]}",
                                title="[tool]Tool Call[/tool]",
                                border_style="yellow",
                            ))
                        else:
                            # Final text response
                            console.print(f"[assistant]Phanos:[/assistant] {item}")
                else:
                    # Simple streaming mode
                    console.print("[assistant]Phanos:[/assistant] ", end="")
                    async for token in chat.send_streaming(user_input):
                        console.print(token, end="", highlight=False)
                    console.print()
            except Exception as e:
                console.print(f"\n[error]Error: {e}[/error]")
                console.print("[info]Is Ollama running? Try: ollama serve[/info]")
                chat.messages.pop()
                continue

            console.print()  # blank line between turns
    finally:
        await bridge.disconnect()


def run() -> None:
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
