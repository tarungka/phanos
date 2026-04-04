# Phanos — Local LLM Chatbot with MCP Tool Integration

## Context

Phanos is a new project to build a chatbot powered by a locally-running Qwen3:14B model via Ollama. The chatbot will be able to call external tools through the Model Context Protocol (MCP), making the local LLM useful for real tasks (file operations, web search, etc.). The project starts simple and grows incrementally.

## Architecture

- **Language:** Python
- **Model:** Qwen3:14B via Ollama (OpenAI-compatible API at `localhost:11434/v1`)
- **Key dependencies:** `openai`, `mcp`, `rich`, `fastapi` + `uvicorn` (phase 3)
- **Approach:** Vanilla Python with openai SDK + MCP Python SDK. No LangChain/LlamaIndex.

## Project Structure

```
phanos/
├── pyproject.toml
├── .gitignore
├── mcp_servers.json         # MCP server configuration
├── src/
│   └── phanos/
│       ├── __init__.py
│       ├── config.py        # Ollama URL, model name, settings
│       ├── chat.py          # Core chat logic (conversation + tool-calling loop)
│       ├── mcp_bridge.py    # MCP client manager + tool<->function-call bridge
│       ├── cli.py           # Rich terminal chat interface
│       └── web/
│           ├── app.py       # FastAPI web server (Phase 3)
│           └── static/      # HTML/JS chat UI (Phase 3)
```

## Phase 1: Simple CLI Chatbot

A working terminal chatbot that talks to Qwen3:14B. No tools, just conversation.

### Components

**`config.py`** — Configuration constants:
- `OLLAMA_BASE_URL = "http://localhost:11434/v1"`
- `MODEL_NAME = "qwen3:14b"`
- Default system prompt

**`chat.py`** — Core `Chat` class:
- Manages conversation history as a list of OpenAI-format messages
- `send(user_message) -> AsyncGenerator[str]` — streams response tokens from Ollama
- Uses `openai.AsyncOpenAI(base_url=..., api_key="ollama")` to talk to Ollama
- Supports system prompt configuration

**`cli.py`** — Terminal interface using `rich`:
- `rich.prompt.Prompt` for user input
- `rich.live.Live` or `rich.console.Console` for streaming assistant output
- `/quit` or `/exit` to end the session
- `/clear` to reset conversation history
- Entry point: `python -m phanos`

### Data Flow

```
User types message
  → cli.py captures input
    → chat.py sends to Ollama via openai SDK (streaming)
      → Ollama returns token stream
    → chat.py yields tokens
  → cli.py renders with rich
```

## Phase 2: MCP Tool Integration

The chatbot gains the ability to call external tools via MCP.

### Components

**`mcp_bridge.py`** — MCP client manager:
- `MCPBridge` class that manages connections to multiple MCP servers
- `connect(config: dict)` — reads `mcp_servers.json`, connects to each server via stdio or HTTP transport
- `get_openai_tools() -> list[dict]` — converts all MCP tools to OpenAI function-calling format. The MCP SDK's `tool.inputSchema` is already JSON Schema, so it maps directly to OpenAI's `parameters` field.
- `call_tool(name: str, arguments: dict) -> str` — dispatches a tool call to the correct MCP server, returns the text result
- `disconnect()` — cleanly shuts down all MCP sessions

**Updated `chat.py`** — Tool-calling loop:
- `send()` now accepts optional `tools` parameter
- After getting a response, checks for tool calls
- If tool calls present: execute via MCPBridge → append tool results to conversation → send again
- Repeats until the model responds with text (no more tool calls)
- Max iteration limit (e.g., 10) to prevent infinite loops

**`mcp_servers.json`** — Server configuration:
```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
    }
  }
}
```

**Updated `cli.py`**:
- Shows tool calls as they happen (tool name + arguments)
- Shows tool results before the final response
- `/tools` command to list available MCP tools

### Tool-Calling Flow

```
User sends message
  → chat.py sends message + MCP tools (as OpenAI functions) to Qwen3
    → Qwen3 responds with tool_calls
      → chat.py dispatches each to mcp_bridge.call_tool()
      → MCP server executes tool, returns result
      → chat.py appends tool results to conversation
      → chat.py sends updated conversation to Qwen3 again
    → Qwen3 responds with final text
  → cli.py renders response
```

### MCP SDK Usage Patterns

Connecting to a stdio MCP server:
```python
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

server_params = StdioServerParameters(command="npx", args=[...])
async with stdio_client(server_params) as (read, write):
    async with ClientSession(read, write) as session:
        await session.initialize()
        tools = await session.list_tools()  # .tools is list of Tool
        result = await session.call_tool("name", arguments={...})  # .content is list of content blocks
```

Converting MCP tools to OpenAI format:
```python
openai_tools = [{
    "type": "function",
    "function": {
        "name": tool.name,
        "description": tool.description or "",
        "parameters": tool.inputSchema,  # already JSON Schema
    },
} for tool in mcp_tools]
```

## Phase 3: Web UI

A simple browser-based chat interface reusing the same core.

### Components

**`web/app.py`** — FastAPI application:
- `GET /` — serves the static chat page
- `WebSocket /ws/chat` — streaming chat endpoint
- Reuses `Chat` + `MCPBridge` from the core modules

**`web/static/index.html`** — Vanilla HTML/JS:
- Chat message display area
- Input box with send button
- WebSocket connection for streaming responses
- Shows tool calls in progress (collapsible)

## Verification

### Phase 1
1. Ensure Ollama is running with `qwen3:14b`: `ollama list`
2. Run `python -m phanos` — should see a chat prompt
3. Type a message — should get a streamed response from Qwen3
4. Type `/quit` — should exit cleanly

### Phase 2
1. Configure an MCP server in `mcp_servers.json` (e.g., filesystem server)
2. Run the chatbot — should show "Connected to X MCP servers"
3. Ask something that requires a tool (e.g., "list files in /tmp")
4. Should see tool call → tool result → final response

### Phase 3
1. Run `python -m phanos.web.app`
2. Open `http://localhost:8000` in browser
3. Send a message — should get streamed response
4. Verify tool calls work through the web interface
