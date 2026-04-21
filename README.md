# Phanos

A local LLM chatbot with MCP tool integration and browser automation — powered by [Ollama](https://ollama.com).

Phanos runs conversations with Gemma4:26B locally while delegating tasks to specialized sub-agents equipped with [Model Context Protocol](https://modelcontextprotocol.io/) tools. Browser automation runs via [browser-use](https://github.com/browser-use/browser-use) with live screencast streaming. Your data stays local — only external MCP servers (search, GitHub, Slack) make outbound requests.

## Features

- **Coordinator-Delegate Architecture** — A coordinator agent delegates tasks to sub-agents with focused tool sets. Tools are discovered dynamically from MCP servers at runtime, not hardcoded.
- **Browser Automation** — Full browser control via `browser-use` with live CDP screencast streaming, user input forwarding (clicks, typing, scrolling), and step-by-step action logging.
- **10 MCP Servers** — Filesystem, web fetch, persistent memory, time, Brave search, sequential thinking, GitHub, Git, Slack, PostgreSQL.
- **Dual Interface** — Rich terminal CLI and a React web application with session management, search, and timeline navigation.
- **Session Persistence** — Conversations saved as JSON with create, load, delete, rename, and search.
- **Context Management** — Automatic message compaction when approaching the 32K context window.
- **Tool Approval** — Write operations require explicit user approval via an event-based approval dialog.
- **Streaming** — Token-by-token output with thinking block support over WebSocket.

## Architecture

```
User Input (Web UI / CLI)
  │
  ▼
┌───────────────────────────────┐
│       Coordinator Agent       │  Gemma4:26B via Ollama
│     (delegate tool only)      │
└──────────┬──────────┬─────────┘
           │          │
     MCP tasks    browser tasks
           │          │
           ▼          ▼
┌──────────────┐ ┌──────────────────┐
│  MCP Sub-Agent│ │ Browser Sub-Agent │
│  (fresh ctx)  │ │  (browser-use)    │
└──────┬───────┘ └────────┬─────────┘
       │                  │
       ▼                  ▼
┌──────────────┐ ┌──────────────────┐
│  MCP Servers  │ │ Chrome (CDP 9222) │
│ (stdio)       │ │ + OpenAI gpt-4o  │
└──────────────┘ └──────────────────┘
```

MCP sub-agents get tools dynamically from `SUBAGENT_SERVER_MAP` — categories like `filesystem`, `fetch`, `git` map to MCP server names, and tools are listed at runtime. The read-only `filesystem` category automatically filters out write operations.

The browser sub-agent runs separately via `browser-use` (not MCP). It uses OpenAI's `gpt-4o` for structured output and streams live CDP frames + screenshots to the frontend.

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Chat LLM | Gemma4:26B via Ollama (OpenAI-compatible API) |
| Browser LLM | OpenAI gpt-4o (configurable via `BROWSER_MODEL`) |
| Backend | Python 3.10+, FastAPI, uvicorn, asyncio |
| Frontend | React 19, TypeScript, Vite, Tailwind CSS, shadcn/ui, Shiki |
| Tools | MCP SDK (stdio transport) |
| Browser | browser-use, Chrome DevTools Protocol (CDP) |
| CLI | Rich |

## Prerequisites

- **Python 3.10+**
- **Node.js** (for frontend and npx-based MCP servers)
- **Ollama** with `gemma4:26b` pulled
- **uv / uvx** (for Python-based MCP servers)
- **Chrome or Chromium** (for browser automation, optional)
- **OpenAI API key** (for browser automation, optional)

## Environment Variables

| Variable | Purpose | Required |
|----------|---------|----------|
| `OPENAI_API_KEY` | Browser automation (gpt-4o) | For browser features |
| `BROWSER_MODEL` | Override browser LLM (default: `gpt-4o`) | No |
| `BRAVE_API_KEY` | Brave web search | For search |
| `GITHUB_PERSONAL_ACCESS_TOKEN` | GitHub API access | For GitHub tools |
| `SLACK_BOT_TOKEN` | Slack messaging | For Slack tools |
| `SLACK_TEAM_ID` | Slack workspace | For Slack tools |

Servers without API keys (filesystem, memory, time, sequential-thinking, git, fetch) work out of the box.

## Installation

```bash
# Clone the repository
git clone https://github.com/tarun-gdk/phanos.git
cd phanos

# Install the Python package
pip install -e .

# Install frontend dependencies
cd frontend
npm install
npm run build
cd ..

# Pull the model
ollama pull gemma4:26b
```

## Usage

### Start Ollama

```bash
ollama serve
```

### CLI Mode

```bash
python -m phanos
```

### Web UI

```bash
uvicorn phanos.web.app:app --host 0.0.0.0 --port 8000
# Open http://localhost:8000
```

### Development

```bash
# Terminal 1: Backend with auto-reload
uvicorn phanos.web.app:app --reload --port 8000

# Terminal 2: Frontend dev server (proxies WebSocket to backend)
cd frontend
npm run dev
# Open http://localhost:5173
```

### Voice Mode (LiveKit)

Voice mode lets you talk to Phanos with your microphone and hear responses
spoken back, while the existing visual UI keeps rendering tool calls,
sub-agent events, and the browser panel. The whole stack is local —
self-hosted LiveKit, faster-whisper STT, Kokoro TTS — and shares the same
`Chat` brain as the text WebSocket so a conversation can mix typing and
talking freely.

```bash
# 1. Bring up the local voice stack (LiveKit + STT + TTS)
docker compose -f docker-compose.voice.yml up -d

# 2. Install voice extras into the Python env
pip install -e '.[voice]'

# 3. Install the LiveKit JS client into the frontend
cd frontend && npm install && cd ..

# 4. Start the LiveKit Agents worker (separate process)
python -m phanos.voice.agent dev

# 5. Run FastAPI and the frontend as usual, then click the mic icon
#    in the chat header.
```

Override defaults via env vars (`LIVEKIT_URL`, `LIVEKIT_API_KEY`,
`LIVEKIT_API_SECRET`, `PHANOS_STT_BASE_URL`, `PHANOS_TTS_BASE_URL`, etc.).
The dev keys baked into `docker-compose.voice.yml` and
`src/phanos/voice/token.py` match — keep them in sync if you change one.

## Sub-Agent Categories

The coordinator delegates tasks by specifying tool categories. Each category maps to one or more MCP servers:

| Category | MCP Server(s) | Purpose |
|----------|--------------|---------|
| `filesystem` | filesystem | Read files and directories (write tools filtered out) |
| `filesystem_write` | filesystem | Create, edit, move, delete files (requires approval) |
| `fetch` | fetch | Read web page content |
| `memory` | memory | Store and recall facts across conversations |
| `time` | time | Current time, timezone conversion |
| `thinking` | sequential-thinking | Complex reasoning, step-by-step analysis |
| `search` | brave-search | Web search via Brave |
| `github` | github | Repositories, issues, pull requests |
| `git` | git | History, diffs, branches, commits |
| `slack` | slack | Send and read Slack messages |
| `database` | postgres | Query PostgreSQL databases |
| `browser` | *(browser-use)* | Interactive web browsing with live screencast |

## Project Structure

```
phanos/
├── src/phanos/
│   ├── __init__.py
│   ├── __main__.py            # Entry point (python -m phanos)
│   ├── cli.py                 # Rich terminal chat interface
│   ├── config.py              # Models, system prompts, sub-agent mapping
│   ├── chat.py                # Core chat loop, tool calling, sub-agent delegation
│   ├── mcp_bridge.py          # MCP server connection manager
│   ├── sessions.py            # Session CRUD and persistence
│   ├── browser_agent.py       # browser-use integration and step handling
│   ├── browser_stream.py      # CDP screencast streaming and input forwarding
│   └── web/
│       └── app.py             # FastAPI server, WebSocket chat, REST APIs
├── frontend/
│   ├── src/
│   │   ├── App.tsx            # Root component with hash routing
│   │   ├── hooks/             # useChat, useSearch, useTimeline
│   │   └── components/
│   │       ├── Sidebar.tsx    # Session list and tools panel
│   │       ├── BrowserDebug.tsx
│   │       ├── chat/          # ChatView, MessageBubble, ToolCallCard, etc.
│   │       ├── code/          # CodeBlock (Shiki), DiffView, FileTree
│   │       └── ui/            # shadcn/ui components
│   ├── package.json
│   ├── vite.config.ts
│   └── tailwind.config.ts
├── tests/
│   └── test_imports.py        # Module imports, dataclass, config, and API tests
├── data/
│   ├── sessions/              # Saved conversation JSON files
│   └── screenshots/           # Browser automation captures
├── mcp_servers.json           # MCP server configuration
└── pyproject.toml             # Python package metadata
```

## Testing

```bash
pytest tests/
```

Tests cover module imports, dataclass instantiation, config consistency (sub-agent categories match delegate tool enums), write tool filtering, browser-use integration, and web API endpoints.
