"""Smoke tests — verify all modules import cleanly and key classes instantiate."""

import pytest


# ── Module imports ──────────────────────────────────────────────────────────

def test_config_imports():
    from phanos.config import (
        OLLAMA_BASE_URL, MODEL_NAME, DEFAULT_SYSTEM_PROMPT,
        DELEGATE_TOOL_DEFINITION, SUBAGENT_SYSTEM_PROMPT,
        SUBAGENT_SERVER_MAP, MAX_TOOL_ITERATIONS, NUM_CTX,
        CONTEXT_WINDOW_SIZE, COMPACTION_THRESHOLD,
    )
    assert isinstance(OLLAMA_BASE_URL, str)
    assert isinstance(MODEL_NAME, str)
    assert isinstance(DELEGATE_TOOL_DEFINITION, dict)
    assert isinstance(SUBAGENT_SERVER_MAP, dict)
    assert NUM_CTX > 0
    assert 0 < COMPACTION_THRESHOLD < 1


def test_chat_imports():
    from phanos.chat import (
        Chat, ThinkingChunk, ContentChunk, ToolCall, SubAgentStart,
        SubAgentThinking, SubAgentToolCall, SubAgentDone,
        SubAgentScreenshot, ApprovalRequest, StreamDone, UsageInfo,
    )
    # Verify dataclasses instantiate
    assert ThinkingChunk(content="test").content == "test"
    assert ContentChunk(content="test").content == "test"
    assert ToolCall(id="1", name="test", arguments={}).result == ""
    assert SubAgentStart(task="test", tools=["fetch"]).task == "test"
    assert SubAgentThinking(content="test").content == "test"
    assert SubAgentToolCall(name="test", arguments={}, result="ok").result == "ok"
    assert SubAgentDone(result="done").result == "done"
    assert SubAgentScreenshot(image="b64", action="click", thinking="eval", step=1, url="http://test").step == 1
    assert ApprovalRequest(tool_call_id="1", name="write", arguments={}).name == "write"
    assert isinstance(StreamDone(), StreamDone)
    assert UsageInfo(prompt_tokens=10, completion_tokens=5, total_tokens=15, context_window=32768).total_tokens == 15


def test_chat_instantiates():
    from phanos.chat import Chat
    chat = Chat()
    assert len(chat.messages) == 1  # system prompt
    assert chat.messages[0]["role"] == "system"


def test_chat_clear():
    from phanos.chat import Chat
    chat = Chat()
    chat._messages.append({"role": "user", "content": "hello"})
    assert len(chat.messages) == 2
    chat.clear()
    assert len(chat.messages) == 1
    assert chat.messages[0]["role"] == "system"


def test_mcp_bridge_imports():
    from phanos.mcp_bridge import MCPBridge
    bridge = MCPBridge()
    assert not bridge.has_tools
    assert bridge.server_count == 0
    assert bridge.tool_names() == []


def test_sessions_imports():
    from phanos.sessions import (
        create_session, load_session, list_sessions,
        delete_session, rename_session, SessionData, SessionMeta,
    )


def test_browser_agent_imports():
    from phanos.browser_agent import run_browser_task, BrowserStep, BrowserDone
    assert BrowserStep(screenshot="", action="test", thinking="", step=1, url="", duration=0.0).step == 1
    assert BrowserDone(result="ok").result == "ok"


def test_browser_use_chatmodel():
    """Verify browser-use's ChatOpenAI works with Ollama params."""
    from browser_use import ChatOpenAI
    llm = ChatOpenAI(
        base_url="http://localhost:11434/v1",
        api_key="ollama",
        model="gemma4:26b",
        timeout=60.0,
        add_schema_to_system_prompt=True,
        dont_force_structured_output=True,
        remove_min_items_from_schema=True,
        remove_defaults_from_schema=True,
    )
    # Should have the provider attribute that browser-use checks
    assert hasattr(llm, 'provider')


def test_browser_use_agent_constructor():
    """Verify Agent constructor works with our params."""
    import os
    from browser_use import Agent, Browser, ChatOpenAI
    # Use a dummy key — we're just testing the constructor, not making API calls
    llm = ChatOpenAI(
        model="gpt-4o-mini",
        api_key=os.environ.get("OPENAI_API_KEY", "sk-test-dummy"),
        timeout=60.0,
    )
    browser = Browser(headless=True, disable_security=True)
    agent = Agent(
        task="test",
        llm=llm,
        browser=browser,
        use_vision=False,
        max_actions_per_step=3,
    )
    assert agent is not None
    assert hasattr(agent.history, 'screenshots')


def test_browser_history_screenshots_api():
    """Verify AgentHistoryList.screenshots() exists and works."""
    from browser_use.agent.views import AgentHistoryList
    history = AgentHistoryList(history=[])
    result = history.screenshots(n_last=1, return_none_if_not_screenshot=False)
    assert isinstance(result, list)
    assert len(result) == 0


def test_browser_constructor():
    """Verify Browser() constructor works with our params."""
    from browser_use import Browser
    b = Browser(
        headless=True,
        disable_security=True,
        window_size={"width": 1280, "height": 720},
    )
    assert b is not None


def test_app_imports():
    from phanos.web.app import app
    assert app.title == "Phanos"


# ── Config consistency ──────────────────────────────────────────────────────

def test_delegate_tool_has_valid_categories():
    """Ensure all categories in the delegate enum are handled."""
    from phanos.config import DELEGATE_TOOL_DEFINITION, SUBAGENT_SERVER_MAP
    enum_values = set(DELEGATE_TOOL_DEFINITION["function"]["parameters"]["properties"]["tools"]["items"]["enum"])
    server_map_keys = set(SUBAGENT_SERVER_MAP.keys())

    # Every enum value (except "browser") must be in SUBAGENT_SERVER_MAP
    for cat in enum_values:
        if cat == "browser":
            continue  # browser is handled by run_browser_subagent, not MCP
        assert cat in server_map_keys, f"Category '{cat}' is in delegate enum but not in SUBAGENT_SERVER_MAP"


def test_system_prompt_mentions_delegate():
    from phanos.config import DEFAULT_SYSTEM_PROMPT
    assert "delegate" in DEFAULT_SYSTEM_PROMPT.lower()


def test_write_patterns():
    from phanos.chat import _is_write_tool
    assert _is_write_tool("write_file")
    assert _is_write_tool("create_directory")
    assert _is_write_tool("delete_entities")
    assert not _is_write_tool("read_file")
    assert not _is_write_tool("list_directory")
    assert not _is_write_tool("fetch")
    assert not _is_write_tool("get_current_time")


# ── Web app routes ──────────────────────────────────────────────────────────

def test_app_session_endpoints():
    """Verify REST endpoints exist and respond."""
    from starlette.testclient import TestClient
    from phanos.web.app import app

    client = TestClient(app)
    r = client.get("/api/sessions")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_app_serves_frontend():
    """Verify the root serves HTML (frontend or fallback)."""
    from starlette.testclient import TestClient
    from phanos.web.app import app

    client = TestClient(app)
    r = client.get("/")
    assert r.status_code == 200
