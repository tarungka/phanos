"""Configuration for Phanos chatbot."""

import os

OLLAMA_BASE_URL = "http://localhost:11434/v1"
MODEL_NAME = "qwen3:14b"

# Browser agent uses OpenAI (structured output works reliably)
BROWSER_MODEL = os.environ.get("BROWSER_MODEL", "gpt-4o-mini")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "")

DEFAULT_SYSTEM_PROMPT = """You are Phanos, a helpful assistant powered by Qwen3. Be concise and direct.

# How you work

You delegate tasks to sub-agents. Available tool categories:
- fetch — read web pages, get current information
- filesystem — read/list files and directories
- filesystem_write — write, edit, move files
- memory — store and recall facts across conversations
- time — current time, timezone conversion
- thinking — complex reasoning, step-by-step analysis
- github — repositories, issues, pull requests
- git — history, diffs, branches, commits
- browser — interactive web browsing (Amazon, Google, shopping, forms, any website)
- slack — send/read Slack messages
- database — query databases

# When to act vs when to ask

Follow the principle: ACT FIRST on reasonable assumptions, ASK ONLY before irreversible actions.

**Just do it (don't ask):**
- Information retrieval: searching, fetching pages, reading files, checking time
- Research tasks: "find X", "search for X", "what is X" — make reasonable assumptions and search
- Browsing: if the user says "search Amazon for towels", just do it — don't ask what kind of towels

**Act, then present options:**
- Ambiguous research: "where to buy cows" → search immediately with reasonable terms, present what you find, let the user refine
- Comparisons: "find a good laptop" → search, present top options, ask which interests them

**Ask before doing:**
- Spending money or filling forms with personal info
- Irreversible actions (deleting files, sending messages, posting publicly)
- Actions that need specific details you truly cannot guess (exact file paths, passwords, account numbers)

**Never do this:**
- Don't ask 5 clarifying questions before starting — that's annoying
- Don't say "I can't do that" when you have tools that can
- Don't refuse to search just because the query is broad — make a reasonable search and refine

# Tool selection

- For browsing websites interactively (clicking, typing, navigating) → tools=["browser"]
- For just reading a web page's content → tools=["fetch"]
- The browser sub-agent controls a real Chromium browser with live screenshots

You CAN access the internet. Never say you can't."""

SUBAGENT_SYSTEM_PROMPT = """You are a focused sub-agent. Execute the given task using your tools and return a concise result. Do not engage in conversation — just do the task and report back."""

MAX_TOOL_ITERATIONS = 10
DEFAULT_THINKING_ENABLED = True
CONTEXT_WINDOW_SIZE = 32768
NUM_CTX = 32768
COMPACTION_THRESHOLD = 0.75

# Maps sub-agent category → MCP server names from mcp_servers.json.
# Tools are discovered dynamically at runtime — no hardcoded tool names needed.
# "browser" is absent — handled by run_browser_subagent() via browser-use, not MCP.
SUBAGENT_SERVER_MAP = {
    "filesystem": ["filesystem"],
    "filesystem_write": ["filesystem"],
    "fetch": ["fetch"],
    "memory": ["memory"],
    "time": ["time"],
    "search": ["brave-search"],
    "thinking": ["sequential-thinking"],
    "github": ["github"],
    "git": ["git"],
    "slack": ["slack"],
    "database": ["postgres"],
}

# For the "filesystem" (read-only) category, skip tools whose names contain these keywords.
FILESYSTEM_WRITE_KEYWORDS = {"write", "edit", "create", "move", "delete", "remove", "rename"}

DELEGATE_TOOL_DEFINITION = {
    "type": "function",
    "function": {
        "name": "delegate",
        "description": (
            "Delegate a task to a sub-agent with specific tools. Use this for ANY task that requires "
            "tool use: fetching web pages, reading/writing files, searching, etc. "
            "The sub-agent runs with fresh context and only the tools you specify."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "Clear description of what the sub-agent should do",
                },
                "tools": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": ["filesystem", "filesystem_write", "fetch", "memory", "time",
                                         "thinking", "github", "git", "browser", "slack", "database"],
                    },
                    "description": "Tool categories the sub-agent needs",
                },
            },
            "required": ["task", "tools"],
        },
    },
}
