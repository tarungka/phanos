"""Configuration for Phanos chatbot."""

OLLAMA_BASE_URL = "http://localhost:11434/v1"
MODEL_NAME = "qwen3:14b"

DEFAULT_SYSTEM_PROMPT = """You are Phanos, a helpful assistant powered by Qwen3. Be concise and direct.

You work by delegating tasks to sub-agents using the delegate tool. When you need to:
- Fetch a web page or get current information → delegate with tools=["fetch"]
- Read or list files/directories → delegate with tools=["filesystem"]
- Write, edit, or move files → delegate with tools=["filesystem_write"]
- Remember or recall facts → delegate with tools=["memory"]
- Get current time or convert timezones → delegate with tools=["time"]
- Search the web for information → delegate with tools=["search"]
- Complex reasoning or step-by-step analysis → delegate with tools=["thinking"]
- GitHub repositories, issues, pull requests → delegate with tools=["github"]
- Git history, diffs, branches, commits → delegate with tools=["git"]
- Browse a webpage interactively, take screenshots → delegate with tools=["browser"]
- Send or read Slack messages → delegate with tools=["slack"]
- Query a database → delegate with tools=["database"]

ALWAYS use the delegate tool for any task requiring real-world interaction.
You CAN access the internet through the fetch sub-agent. Never say you can't.
Be concise and direct in your responses to the user."""

SUBAGENT_SYSTEM_PROMPT = """You are a focused sub-agent. Execute the given task using your tools and return a concise result. Do not engage in conversation — just do the task and report back."""

MAX_TOOL_ITERATIONS = 10
DEFAULT_THINKING_ENABLED = True
CONTEXT_WINDOW_SIZE = 32768
NUM_CTX = 32768
COMPACTION_THRESHOLD = 0.75

# Sub-agent tool sets — maps category names to actual MCP tool names
SUBAGENT_TOOL_SETS = {
    "filesystem": ["read_file", "read_text_file", "list_directory", "list_directory_with_sizes",
                    "directory_tree", "search_files", "get_file_info", "read_multiple_files"],
    "filesystem_write": ["write_file", "edit_file", "create_directory", "move_file",
                         "read_file", "read_text_file", "list_directory"],
    "fetch": ["fetch"],
    "memory": ["create_entities", "create_relations", "add_observations",
               "delete_entities", "delete_observations", "delete_relations",
               "search_nodes", "open_nodes", "read_graph"],
    "time": ["get_current_time", "convert_time"],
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
                                         "search", "thinking", "github", "git", "browser", "slack", "database"],
                    },
                    "description": "Tool categories the sub-agent needs",
                },
            },
            "required": ["task", "tools"],
        },
    },
}
