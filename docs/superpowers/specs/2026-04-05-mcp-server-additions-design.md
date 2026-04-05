# MCP Server Additions Design

## Context

Phanos currently has 4 MCP servers (filesystem, fetch, memory, time) providing basic file, web, memory, and time capabilities. The goal is to expand to ~11 servers covering web search, reasoning, code management, browser automation, communication, and database access — making Phanos a comprehensive local assistant.

Phanos uses a coordinator/sub-agent architecture where the main chat agent only has a `delegate` tool. All MCP tools are accessed exclusively through sub-agents.

## New MCP Servers (7 additions)

### 1. Brave Search
- **Package:** `@modelcontextprotocol/server-brave-search`
- **Transport:** `npx -y @modelcontextprotocol/server-brave-search`
- **Env:** `BRAVE_API_KEY` (free tier: 2,000 queries/month at brave.com/search/api)
- **Purpose:** Web search — replaces needing to fetch+parse search engine pages
- **Sub-agent category:** `search`

### 2. Sequential Thinking
- **Package:** `@modelcontextprotocol/server-sequential-thinking`
- **Transport:** `npx -y @modelcontextprotocol/server-sequential-thinking`
- **Env:** None
- **Purpose:** Step-by-step reasoning for complex problems. Especially valuable for a 14B model that benefits from structured thinking.
- **Sub-agent category:** `thinking`

### 3. GitHub
- **Package:** `@modelcontextprotocol/server-github`
- **Transport:** `npx -y @modelcontextprotocol/server-github`
- **Env:** `GITHUB_PERSONAL_ACCESS_TOKEN`
- **Purpose:** Manage repos, issues, PRs, search code on GitHub
- **Sub-agent category:** `github`
- **Note:** Package is deprecated but still functional. Monitor for official replacement.

### 4. Git
- **Package:** `mcp-server-git` (Python/uvx)
- **Transport:** `uvx mcp-server-git --repository /mnt/md0/github`
- **Env:** None
- **Purpose:** Local git operations — log, diff, status, blame without needing shell access
- **Sub-agent category:** `git`

### 5. Puppeteer
- **Package:** `@modelcontextprotocol/server-puppeteer`
- **Transport:** `npx -y @modelcontextprotocol/server-puppeteer`
- **Env:** None
- **Purpose:** Browser automation — navigate pages, take screenshots, interact with web UIs
- **Sub-agent category:** `browser`
- **Note:** Package deprecated but functional. Consider `@hisma/server-puppeteer` if issues arise.

### 6. Slack
- **Package:** `@modelcontextprotocol/server-slack`
- **Transport:** `npx -y @modelcontextprotocol/server-slack`
- **Env:** `SLACK_BOT_TOKEN`, `SLACK_TEAM_ID`
- **Purpose:** Read/send Slack messages, search channels, manage workspace
- **Sub-agent category:** `slack`
- **Note:** Requires creating a Slack app at api.slack.com with bot token scopes.

### 7. PostgreSQL
- **Package:** `@zeddotdev/postgres-context-server` (NOT the deprecated `@modelcontextprotocol/server-postgres` which has SQL injection vulnerabilities)
- **Transport:** `npx -y @zeddotdev/postgres-context-server`
- **Env:** Database connection string passed as argument
- **Purpose:** Query PostgreSQL databases via natural language
- **Sub-agent category:** `database`

## mcp_servers.json Changes

The full updated config:

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/home/tarun", "/tmp"]
    },
    "fetch": {
      "command": "uvx",
      "args": ["mcp-server-fetch"]
    },
    "memory": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-memory"]
    },
    "time": {
      "command": "uvx",
      "args": ["mcp-server-time"]
    },
    "brave-search": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-brave-search"],
      "env": {
        "BRAVE_API_KEY": "${BRAVE_API_KEY}"
      }
    },
    "sequential-thinking": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"]
    },
    "github": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {
        "GITHUB_PERSONAL_ACCESS_TOKEN": "${GITHUB_PERSONAL_ACCESS_TOKEN}"
      }
    },
    "git": {
      "command": "uvx",
      "args": ["mcp-server-git", "--repository", "/mnt/md0/github"]
    },
    "puppeteer": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-puppeteer"]
    },
    "slack": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-slack"],
      "env": {
        "SLACK_BOT_TOKEN": "${SLACK_BOT_TOKEN}",
        "SLACK_TEAM_ID": "${SLACK_TEAM_ID}"
      }
    },
    "postgres": {
      "command": "npx",
      "args": ["-y", "@zeddotdev/postgres-context-server", "postgresql://user:pass@localhost:5432/dbname"]
    }
  }
}
```

Note: `${VAR}` placeholders must be replaced with actual values or loaded from environment.

## config.py Changes

### SUBAGENT_TOOL_SETS

Add new categories. Exact tool names need to be verified by connecting to each server and calling `list_tools()`, but expected names based on documentation:

```python
SUBAGENT_TOOL_SETS = {
    # Existing
    "filesystem": ["read_file", "read_text_file", "list_directory", "list_directory_with_sizes",
                    "directory_tree", "search_files", "get_file_info", "read_multiple_files"],
    "filesystem_write": ["write_file", "edit_file", "create_directory", "move_file",
                         "read_file", "read_text_file", "list_directory"],
    "fetch": ["fetch"],
    "memory": ["create_entities", "create_relations", "add_observations",
               "delete_entities", "delete_observations", "delete_relations",
               "search_nodes", "open_nodes", "read_graph"],
    "time": ["get_current_time", "convert_time"],

    # New
    "search": ["brave_web_search", "brave_local_search"],
    "thinking": ["sequentialthinking"],
    "github": ["create_or_update_file", "search_repositories", "create_repository",
               "get_file_contents", "push_files", "create_issue", "create_pull_request",
               "fork_repository", "create_branch", "list_commits", "list_issues",
               "update_issue", "add_issue_comment", "search_code", "search_issues",
               "get_issue", "get_pull_request", "list_pull_requests",
               "create_pull_request_review"],
    "git": ["git_status", "git_diff_unstaged", "git_diff_staged", "git_commit",
            "git_add", "git_reset", "git_log", "git_create_branch",
            "git_checkout", "git_show", "git_init", "git_clone"],
    "browser": ["puppeteer_navigate", "puppeteer_screenshot", "puppeteer_click",
                "puppeteer_fill", "puppeteer_select", "puppeteer_hover",
                "puppeteer_evaluate"],
    "slack": ["list_channels", "post_message", "reply_to_thread",
              "add_reaction", "get_channel_history", "get_thread_replies",
              "get_users", "get_user_profile", "search_messages"],
    "database": ["query"],
}
```

### DELEGATE_TOOL_DEFINITION

Update the `enum` in the tools parameter:

```python
"enum": ["filesystem", "filesystem_write", "fetch", "memory", "time",
         "search", "thinking", "github", "git", "browser", "slack", "database"],
```

### DEFAULT_SYSTEM_PROMPT

Add delegation instructions for new categories:

```
- Search the web for information → delegate with tools=["search"]
- Complex reasoning or step-by-step analysis → delegate with tools=["thinking"]
- GitHub repositories, issues, pull requests → delegate with tools=["github"]
- Git history, diffs, branches, commits → delegate with tools=["git"]
- Browse a webpage interactively, take screenshots → delegate with tools=["browser"]
- Send or read Slack messages → delegate with tools=["slack"]
- Query a database → delegate with tools=["database"]
```

## Write-Protected Tools

The existing tool approval mechanism in `chat.py` checks for write-like tool names. New tools that need approval:

- `git`: `git_commit`, `git_add`, `git_reset`, `git_create_branch`, `git_checkout`, `git_clone`, `git_init`
- `github`: `create_or_update_file`, `push_files`, `create_issue`, `create_pull_request`, `create_repository`, `fork_repository`, `create_branch`, `update_issue`, `add_issue_comment`, `create_pull_request_review`
- `slack`: `post_message`, `reply_to_thread`, `add_reaction`
- `database`: `query` (if it supports writes)
- `browser`: `puppeteer_click`, `puppeteer_fill`, `puppeteer_select` (these interact with live pages)

The existing keyword-based check (`write`, `create`, `delete`, `move`, `edit`, `post`, `add`, `push`, `update`, `commit`, `reset`, `fork`, `clone`, `init`) should catch most of these automatically.

## API Key Setup Checklist

1. **Brave Search:** Sign up at brave.com/search/api → free tier (2,000 queries/month)
2. **GitHub:** GitHub Settings → Developer settings → Personal access tokens → Generate (scopes: repo, read:org)
3. **Slack:** api.slack.com → Create New App → Add bot token scopes (channels:history, channels:read, chat:write, search:read, users:read) → Install to workspace
4. **PostgreSQL:** Supply your connection string (host, port, user, password, database)

## Verification

1. Start Phanos with updated `mcp_servers.json`
2. Run `/tools` in the CLI to verify all new MCP tools are discovered
3. Test each new sub-agent category:
   - `search`: "Search the web for Python 3.13 release notes"
   - `thinking`: "Think step by step about how to design a REST API for a todo app"
   - `github`: "List my recent GitHub repositories"
   - `git`: "Show the git log for the phanos repo"
   - `browser`: "Navigate to example.com and take a screenshot"
   - `slack`: "List my Slack channels"
   - `database`: "Show all tables in the database"
4. Verify write-protected tools require user approval
5. Verify the coordinator never receives MCP tools directly — only the delegate tool
