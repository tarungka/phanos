# Settings Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a full control-panel settings page at `/#/settings` that lets the user tweak every runtime parameter — chat model (Ollama/OpenAI/Anthropic/Gemini), generation params, system prompt, agent behavior, browser sub-agent, MCP servers, API keys — with hot reload.

**Architecture:** Backend gets a `Settings` singleton backed by `data/settings.json` plus a four-adapter `LLMProvider` layer. `chat.py` and `browser_agent.py` read from the live settings on each turn. Frontend gets a new `/#/settings` route with a sidebar-nav + sticky-save-bar layout, reusable field primitives, and a `useSettings` hook.

**Tech Stack:** Python 3.10+ / FastAPI / `openai` / `anthropic` / `google-genai` SDKs; React 19 / TypeScript / Vite / Tailwind / shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-04-11-settings-dashboard-design.md`

---

## Task 1: Settings dataclass + JSON load/save

**Files:**
- Create: `src/phanos/settings.py`
- Create: `tests/test_settings.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_settings.py
import json
from pathlib import Path
import pytest
from phanos.settings import Settings, ChatSettings, load_settings, save_settings


def test_defaults_load_when_file_missing(tmp_path):
    path = tmp_path / "settings.json"
    s = load_settings(path)
    assert s.chat.provider == "ollama"
    assert s.chat.model == "gemma4:26b"
    assert s.chat.temperature == 0.7
    assert s.agent.max_tool_iterations == 10
    assert "filesystem" in s.mcp.enabled


def test_round_trip(tmp_path):
    path = tmp_path / "settings.json"
    s = load_settings(path)
    s.chat.temperature = 0.3
    s.chat.model = "qwen3:14b"
    save_settings(s, path)

    s2 = load_settings(path)
    assert s2.chat.temperature == 0.3
    assert s2.chat.model == "qwen3:14b"


def test_partial_file_merges_with_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({"chat": {"temperature": 0.1}}))

    s = load_settings(path)
    assert s.chat.temperature == 0.1
    assert s.chat.model == "gemma4:26b"  # default preserved
    assert s.agent.max_tool_iterations == 10  # default preserved


def test_invalid_json_falls_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not valid json")
    s = load_settings(path)
    assert s.chat.model == "gemma4:26b"


def test_on_change_subscriber_notified(tmp_path):
    path = tmp_path / "settings.json"
    s = load_settings(path)
    fired = []
    s.on_change(lambda new: fired.append(new))
    s.notify()
    assert len(fired) == 1
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `pytest tests/test_settings.py -v`
Expected: FAIL — `phanos.settings` doesn't exist.

- [ ] **Step 3: Implement `src/phanos/settings.py`**

```python
"""Runtime-editable settings persisted to data/settings.json."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any

from phanos.config import (
    COMPACTION_THRESHOLD,
    DEFAULT_SYSTEM_PROMPT,
    MAX_TOOL_ITERATIONS,
    MODEL_NAME,
    NUM_CTX,
    OLLAMA_BASE_URL,
)

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS_PATH = Path("data/settings.json")


@dataclass
class ChatSettings:
    provider: str = "ollama"
    model: str = MODEL_NAME
    custom_model: str = ""
    temperature: float = 0.7
    top_p: float = 1.0
    max_tokens: int = 4096
    num_ctx: int = NUM_CTX
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    thinking_enabled: bool = True


@dataclass
class AgentSettings:
    max_tool_iterations: int = MAX_TOOL_ITERATIONS
    compaction_threshold: float = COMPACTION_THRESHOLD


@dataclass
class BrowserSettings:
    provider: str = "openai"
    model: str = "gpt-4o"
    headless: bool = True
    max_actions_per_step: int = 4
    max_steps: int = 25


@dataclass
class McpSettings:
    enabled: list[str] = field(default_factory=lambda: [
        "filesystem", "fetch", "memory", "time", "github", "git",
    ])


@dataclass
class ApiKeys:
    openai: str = ""
    anthropic: str = ""
    gemini: str = ""
    ollama_url: str = OLLAMA_BASE_URL


@dataclass
class Settings:
    chat: ChatSettings = field(default_factory=ChatSettings)
    agent: AgentSettings = field(default_factory=AgentSettings)
    browser: BrowserSettings = field(default_factory=BrowserSettings)
    mcp: McpSettings = field(default_factory=McpSettings)
    api_keys: ApiKeys = field(default_factory=ApiKeys)
    active_preset: str = "default"

    _subscribers: list[Callable[["Settings"], None]] = field(
        default_factory=list, repr=False, compare=False
    )

    def on_change(self, cb: Callable[["Settings"], None]) -> None:
        self._subscribers.append(cb)

    def notify(self) -> None:
        for cb in list(self._subscribers):
            try:
                cb(self)
            except Exception:
                logger.exception("Settings subscriber failed")

    def to_dict(self) -> dict[str, Any]:
        out = {}
        for f in fields(self):
            if f.name.startswith("_"):
                continue
            val = getattr(self, f.name)
            out[f.name] = asdict(val) if is_dataclass(val) else val
        return out


def _merge_section(target: Any, data: dict) -> None:
    for key, value in data.items():
        if hasattr(target, key):
            setattr(target, key, value)


def load_settings(path: Path = DEFAULT_SETTINGS_PATH) -> Settings:
    s = Settings()
    if not path.exists():
        return s
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError:
        logger.warning("Invalid settings.json — falling back to defaults")
        return s

    for section_name in ("chat", "agent", "browser", "mcp", "api_keys"):
        section_data = raw.get(section_name)
        if isinstance(section_data, dict):
            _merge_section(getattr(s, section_name), section_data)
    if "active_preset" in raw:
        s.active_preset = raw["active_preset"]
    return s


def save_settings(s: Settings, path: Path = DEFAULT_SETTINGS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(s.to_dict(), indent=2))


_global: Settings | None = None


def get_settings() -> Settings:
    global _global
    if _global is None:
        _global = load_settings()
    return _global


def set_global(s: Settings) -> None:
    global _global
    _global = s
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `pytest tests/test_settings.py -v`
Expected: PASS (5 tests)

- [ ] **Step 5: Commit**

```bash
git add src/phanos/settings.py tests/test_settings.py
git commit -m "feat(settings): add Settings dataclass with JSON persistence"
```

---

## Task 2: LLMProvider protocol and factory

**Files:**
- Create: `src/phanos/providers/__init__.py`
- Create: `src/phanos/providers/base.py`
- Create: `tests/test_providers_factory.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers_factory.py
import pytest
from phanos.providers import build_provider
from phanos.settings import Settings


def test_build_ollama_provider():
    s = Settings()
    s.chat.provider = "ollama"
    p = build_provider(s.chat, s.api_keys)
    assert p.name == "ollama"


def test_build_openai_provider():
    s = Settings()
    s.chat.provider = "openai"
    s.chat.model = "gpt-4o-mini"
    s.api_keys.openai = "sk-fake"
    p = build_provider(s.chat, s.api_keys)
    assert p.name == "openai"


def test_unknown_provider_raises():
    s = Settings()
    s.chat.provider = "nonsense"
    with pytest.raises(ValueError, match="Unknown provider"):
        build_provider(s.chat, s.api_keys)
```

- [ ] **Step 2: Run the test, verify failure**

Run: `pytest tests/test_providers_factory.py -v`
Expected: FAIL — module doesn't exist.

- [ ] **Step 3: Implement `src/phanos/providers/base.py`**

```python
"""LLMProvider protocol — all chat providers implement this."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ChatChunk:
    """One streaming chunk from the model."""
    content: str = ""
    thinking: str = ""
    tool_calls: list[dict] | None = None
    finish_reason: str | None = None


class LLMProvider(Protocol):
    name: str

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]: ...

    def supports_vision(self) -> bool: ...
    def supports_tools(self) -> bool: ...
```

- [ ] **Step 4: Implement `src/phanos/providers/__init__.py`**

```python
"""Provider factory."""

from __future__ import annotations

from phanos.providers.base import ChatChunk, LLMProvider
from phanos.settings import ApiKeys, ChatSettings

__all__ = ["ChatChunk", "LLMProvider", "build_provider"]


def build_provider(chat: ChatSettings, keys: ApiKeys) -> LLMProvider:
    name = chat.provider
    if name in ("ollama", "openai"):
        from phanos.providers.openai_compat import OpenAICompatProvider
        if name == "ollama":
            return OpenAICompatProvider(
                name="ollama", base_url=keys.ollama_url, api_key="ollama"
            )
        return OpenAICompatProvider(
            name="openai", base_url="https://api.openai.com/v1", api_key=keys.openai
        )
    if name == "anthropic":
        from phanos.providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider(api_key=keys.anthropic)
    if name == "gemini":
        from phanos.providers.gemini_provider import GeminiProvider
        return GeminiProvider(api_key=keys.gemini)
    raise ValueError(f"Unknown provider: {name}")
```

- [ ] **Step 5: Commit (test will still fail until Task 3)**

```bash
git add src/phanos/providers/__init__.py src/phanos/providers/base.py tests/test_providers_factory.py
git commit -m "feat(providers): add LLMProvider protocol and factory"
```

---

## Task 3: OpenAI-compatible provider (OpenAI + Ollama)

**Files:**
- Create: `src/phanos/providers/openai_compat.py`
- Create: `tests/test_providers_openai.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_providers_openai.py
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from phanos.providers.openai_compat import OpenAICompatProvider


@pytest.mark.asyncio
async def test_stream_yields_content_chunks():
    provider = OpenAICompatProvider(name="ollama", base_url="http://x", api_key="k")

    async def fake_stream():
        for text in ["Hello", " world"]:
            chunk = MagicMock()
            chunk.choices = [MagicMock()]
            chunk.choices[0].delta.content = text
            chunk.choices[0].delta.tool_calls = None
            chunk.choices[0].finish_reason = None
            yield chunk

    mock_client = MagicMock()
    mock_client.chat.completions.create = AsyncMock(return_value=fake_stream())
    provider._client = mock_client

    chunks = []
    async for c in provider.stream_chat(
        messages=[{"role": "user", "content": "hi"}],
        tools=None,
        model="gemma4:26b",
        temperature=0.7,
    ):
        chunks.append(c)

    assert "Hello" in "".join(c.content for c in chunks)
    assert " world" in "".join(c.content for c in chunks)
```

- [ ] **Step 2: Run test, verify failure**

Run: `pytest tests/test_providers_openai.py -v`
Expected: FAIL — module doesn't exist.

- [ ] **Step 3: Implement `src/phanos/providers/openai_compat.py`**

```python
"""OpenAI-compatible provider — powers both OpenAI and Ollama."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from phanos.providers.base import ChatChunk


class OpenAICompatProvider:
    def __init__(self, name: str, base_url: str, api_key: str):
        self.name = name
        self._client = AsyncOpenAI(base_url=base_url, api_key=api_key or "none")

    def supports_vision(self) -> bool:
        return True

    def supports_tools(self) -> bool:
        return True

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]:
        kwargs: dict[str, Any] = {
            "model": params.get("model"),
            "messages": messages,
            "stream": True,
            "temperature": params.get("temperature", 0.7),
            "top_p": params.get("top_p", 1.0),
        }
        if params.get("max_tokens"):
            kwargs["max_tokens"] = params["max_tokens"]
        if tools:
            kwargs["tools"] = tools
        if self.name == "ollama" and params.get("num_ctx"):
            kwargs["extra_body"] = {"options": {"num_ctx": params["num_ctx"]}}

        stream = await self._client.chat.completions.create(**kwargs)

        pending_tool_calls: dict[int, dict] = {}
        async for chunk in stream:
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            finish = chunk.choices[0].finish_reason

            if delta.content:
                yield ChatChunk(content=delta.content)

            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in pending_tool_calls:
                        pending_tool_calls[idx] = {
                            "id": tc.id or "",
                            "name": "",
                            "arguments": "",
                        }
                    if tc.function.name:
                        pending_tool_calls[idx]["name"] += tc.function.name
                    if tc.function.arguments:
                        pending_tool_calls[idx]["arguments"] += tc.function.arguments

            if finish:
                if pending_tool_calls:
                    yield ChatChunk(
                        tool_calls=list(pending_tool_calls.values()),
                        finish_reason=finish,
                    )
                else:
                    yield ChatChunk(finish_reason=finish)
```

- [ ] **Step 4: Install `pytest-asyncio` if missing**

Run: `pip install pytest-asyncio` then add `asyncio_mode = "auto"` under `[tool.pytest.ini_options]` in `pyproject.toml` if the project doesn't already configure it. Skip this step if already installed.

- [ ] **Step 5: Run both tests**

Run: `pytest tests/test_providers_openai.py tests/test_providers_factory.py -v`
Expected: PASS (4 tests)

- [ ] **Step 6: Commit**

```bash
git add src/phanos/providers/openai_compat.py tests/test_providers_openai.py
git commit -m "feat(providers): add OpenAI-compatible provider for OpenAI+Ollama"
```

---

## Task 4: Anthropic provider

**Files:**
- Create: `src/phanos/providers/anthropic_provider.py`
- Create: `tests/test_providers_anthropic.py`
- Modify: `pyproject.toml` (add `anthropic>=0.40`)

- [ ] **Step 1: Add `anthropic` dep**

Edit `pyproject.toml` dependencies list — append `"anthropic>=0.40",` inside the `dependencies = [...]` array.
Run: `pip install anthropic>=0.40`

- [ ] **Step 2: Write the failing test**

```python
# tests/test_providers_anthropic.py
from phanos.providers.anthropic_provider import AnthropicProvider, _translate_messages


def test_translate_hoists_system_message():
    messages = [
        {"role": "system", "content": "You are Phanos."},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    system, user_msgs = _translate_messages(messages)
    assert system == "You are Phanos."
    assert len(user_msgs) == 2
    assert user_msgs[0]["role"] == "user"
    assert user_msgs[1]["role"] == "assistant"


def test_translate_handles_multimodal_content():
    messages = [
        {"role": "user", "content": [
            {"type": "text", "text": "what is this?"},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,abc"}},
        ]},
    ]
    _, user_msgs = _translate_messages(messages)
    parts = user_msgs[0]["content"]
    assert any(p["type"] == "text" for p in parts)
    assert any(p["type"] == "image" for p in parts)


def test_translate_tool_result_messages():
    messages = [
        {"role": "tool", "tool_call_id": "abc123", "content": "result"},
    ]
    _, user_msgs = _translate_messages(messages)
    assert user_msgs[0]["role"] == "user"
    assert user_msgs[0]["content"][0]["type"] == "tool_result"
    assert user_msgs[0]["content"][0]["tool_use_id"] == "abc123"
```

- [ ] **Step 3: Run test, verify failure**

Run: `pytest tests/test_providers_anthropic.py -v`
Expected: FAIL — module doesn't exist.

- [ ] **Step 4: Implement `src/phanos/providers/anthropic_provider.py`**

```python
"""Anthropic Claude provider — translates OpenAI-format ↔ Anthropic format."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator
from typing import Any

from phanos.providers.base import ChatChunk


def _decode_data_url(url: str) -> tuple[str, str]:
    # "data:image/jpeg;base64,xxxx" -> ("image/jpeg", "xxxx")
    header, data = url.split(",", 1)
    media_type = header.split(";")[0].removeprefix("data:")
    return media_type, data


def _translate_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    """Return (system_prompt, anthropic_messages)."""
    system_parts: list[str] = []
    out: list[dict] = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")

        if role == "system":
            if isinstance(content, str):
                system_parts.append(content)
            continue

        if role == "tool":
            out.append({
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": m.get("tool_call_id", ""),
                    "content": content if isinstance(content, str) else str(content),
                }],
            })
            continue

        if role == "assistant" and m.get("tool_calls"):
            blocks = []
            if isinstance(content, str) and content:
                blocks.append({"type": "text", "text": content})
            for tc in m["tool_calls"]:
                blocks.append({
                    "type": "tool_use",
                    "id": tc["id"],
                    "name": tc["function"]["name"],
                    "input": tc["function"].get("arguments_parsed", {}),
                })
            out.append({"role": "assistant", "content": blocks})
            continue

        if isinstance(content, list):
            blocks = []
            for part in content:
                if part.get("type") == "text":
                    blocks.append({"type": "text", "text": part["text"]})
                elif part.get("type") == "image_url":
                    media_type, data = _decode_data_url(part["image_url"]["url"])
                    blocks.append({
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,
                            "data": data,
                        },
                    })
            out.append({"role": role, "content": blocks})
        else:
            out.append({"role": role, "content": content})

    return "\n\n".join(system_parts), out


def _translate_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    out = []
    for t in tools:
        fn = t["function"]
        out.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "input_schema": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return out


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, api_key: str):
        from anthropic import AsyncAnthropic
        self._client = AsyncAnthropic(api_key=api_key or "none")

    def supports_vision(self) -> bool:
        return True

    def supports_tools(self) -> bool:
        return True

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]:
        system, anth_messages = _translate_messages(messages)
        anth_tools = _translate_tools(tools)

        kwargs: dict[str, Any] = {
            "model": params.get("model", "claude-opus-4-5"),
            "messages": anth_messages,
            "max_tokens": params.get("max_tokens", 4096),
            "temperature": params.get("temperature", 0.7),
        }
        if system:
            kwargs["system"] = system
        if anth_tools:
            kwargs["tools"] = anth_tools

        async with self._client.messages.stream(**kwargs) as stream:
            current_tool: dict | None = None
            async for event in stream:
                etype = getattr(event, "type", None)
                if etype == "content_block_delta":
                    delta = event.delta
                    if getattr(delta, "type", None) == "text_delta":
                        yield ChatChunk(content=delta.text)
                    elif getattr(delta, "type", None) == "input_json_delta":
                        if current_tool is not None:
                            current_tool["arguments"] += delta.partial_json
                elif etype == "content_block_start":
                    block = event.content_block
                    if getattr(block, "type", None) == "tool_use":
                        current_tool = {
                            "id": block.id,
                            "name": block.name,
                            "arguments": "",
                        }
                elif etype == "content_block_stop":
                    if current_tool is not None:
                        yield ChatChunk(tool_calls=[current_tool])
                        current_tool = None
                elif etype == "message_stop":
                    yield ChatChunk(finish_reason="stop")
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_providers_anthropic.py -v`
Expected: PASS (3 tests)

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml src/phanos/providers/anthropic_provider.py tests/test_providers_anthropic.py
git commit -m "feat(providers): add Anthropic Claude provider"
```

---

## Task 5: Gemini provider

**Files:**
- Create: `src/phanos/providers/gemini_provider.py`
- Create: `tests/test_providers_gemini.py`
- Modify: `pyproject.toml` (add `google-genai>=0.3`)

- [ ] **Step 1: Add dep**

Append `"google-genai>=0.3",` to `pyproject.toml` `dependencies`.
Run: `pip install google-genai>=0.3`

- [ ] **Step 2: Write the failing test**

```python
# tests/test_providers_gemini.py
from phanos.providers.gemini_provider import _translate_messages, _translate_tools


def test_translate_maps_roles():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    sys, contents = _translate_messages(messages)
    assert sys == "sys"
    assert contents[0]["role"] == "user"
    assert contents[1]["role"] == "model"  # Gemini uses "model" for assistant


def test_translate_tools_shape():
    tools = [{
        "type": "function",
        "function": {
            "name": "search",
            "description": "do search",
            "parameters": {"type": "object", "properties": {"q": {"type": "string"}}},
        },
    }]
    out = _translate_tools(tools)
    assert out[0]["function_declarations"][0]["name"] == "search"
```

- [ ] **Step 3: Run test, verify failure**

Run: `pytest tests/test_providers_gemini.py -v`
Expected: FAIL — module doesn't exist.

- [ ] **Step 4: Implement `src/phanos/providers/gemini_provider.py`**

```python
"""Google Gemini provider."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from phanos.providers.base import ChatChunk


def _translate_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    system_parts: list[str] = []
    contents: list[dict] = []
    for m in messages:
        role = m["role"]
        content = m.get("content", "")
        if role == "system":
            if isinstance(content, str):
                system_parts.append(content)
            continue
        if role == "tool":
            contents.append({
                "role": "user",
                "parts": [{
                    "function_response": {
                        "name": m.get("name", "tool"),
                        "response": {"result": content},
                    }
                }],
            })
            continue

        mapped_role = "model" if role == "assistant" else "user"
        if isinstance(content, list):
            parts = []
            for p in content:
                if p.get("type") == "text":
                    parts.append({"text": p["text"]})
                elif p.get("type") == "image_url":
                    url = p["image_url"]["url"]
                    header, data = url.split(",", 1)
                    mime = header.split(";")[0].removeprefix("data:")
                    parts.append({
                        "inline_data": {"mime_type": mime, "data": data}
                    })
            contents.append({"role": mapped_role, "parts": parts})
        else:
            contents.append({"role": mapped_role, "parts": [{"text": content}]})
    return "\n\n".join(system_parts), contents


def _translate_tools(tools: list[dict] | None) -> list[dict] | None:
    if not tools:
        return None
    decls = []
    for t in tools:
        fn = t["function"]
        decls.append({
            "name": fn["name"],
            "description": fn.get("description", ""),
            "parameters": fn.get("parameters", {"type": "object", "properties": {}}),
        })
    return [{"function_declarations": decls}]


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str):
        from google import genai
        self._client = genai.Client(api_key=api_key or "none")

    def supports_vision(self) -> bool:
        return True

    def supports_tools(self) -> bool:
        return True

    async def stream_chat(
        self,
        messages: list[dict],
        tools: list[dict] | None,
        **params: Any,
    ) -> AsyncIterator[ChatChunk]:
        system, contents = _translate_messages(messages)
        gem_tools = _translate_tools(tools)

        config: dict[str, Any] = {
            "temperature": params.get("temperature", 0.7),
            "top_p": params.get("top_p", 1.0),
            "max_output_tokens": params.get("max_tokens", 4096),
        }
        if system:
            config["system_instruction"] = system
        if gem_tools:
            config["tools"] = gem_tools

        stream = await self._client.aio.models.generate_content_stream(
            model=params.get("model", "gemini-2.0-flash"),
            contents=contents,
            config=config,
        )
        async for event in stream:
            if event.text:
                yield ChatChunk(content=event.text)
            if getattr(event, "candidates", None):
                for cand in event.candidates:
                    for part in getattr(cand.content, "parts", []) or []:
                        fc = getattr(part, "function_call", None)
                        if fc:
                            yield ChatChunk(tool_calls=[{
                                "id": fc.name,
                                "name": fc.name,
                                "arguments": json.dumps(dict(fc.args or {})),
                            }])
        yield ChatChunk(finish_reason="stop")
```

- [ ] **Step 5: Run tests**

Run: `pytest tests/test_providers_gemini.py -v`
Expected: PASS (2 tests)

- [ ] **Step 6: Commit**

```bash
git add pyproject.toml src/phanos/providers/gemini_provider.py tests/test_providers_gemini.py
git commit -m "feat(providers): add Google Gemini provider"
```

---

## Task 6: Rewire `chat.py` to read from settings + provider

**Files:**
- Modify: `src/phanos/chat.py`
- Modify: `src/phanos/config.py` (no longer the source of truth but stays as defaults)

- [ ] **Step 1: Open `src/phanos/chat.py` and locate the constructor**

Find the `Chat` class `__init__` (currently reads module constants from `config.py`).

- [ ] **Step 2: Replace the imports and constructor**

Replace the import block at the top of `chat.py` with:

```python
from phanos.providers import build_provider
from phanos.providers.base import ChatChunk
from phanos.settings import Settings, get_settings
from phanos.config import DELEGATE_TOOL_DEFINITION, FILESYSTEM_WRITE_KEYWORDS, SUBAGENT_SERVER_MAP, SUBAGENT_SYSTEM_PROMPT
```

In the `Chat.__init__`, replace any direct use of `MODEL_NAME`, `OLLAMA_BASE_URL`, `NUM_CTX`, `DEFAULT_SYSTEM_PROMPT` with `self._settings = settings or get_settings()` and read values as `self._settings.chat.model`, etc. Delete the line creating `AsyncOpenAI` — replace with `self._provider = build_provider(self._settings.chat, self._settings.api_keys)`.

Add this method on `Chat`:

```python
def reload_settings(self) -> None:
    """Re-read live settings and rebuild the provider."""
    self._settings = get_settings()
    self._provider = build_provider(self._settings.chat, self._settings.api_keys)
```

- [ ] **Step 3: Replace the streaming call**

Find the existing `await self._client.chat.completions.create(...)` call inside the chat loop. Replace it with:

```python
params = {
    "model": self._settings.chat.model,
    "temperature": self._settings.chat.temperature,
    "top_p": self._settings.chat.top_p,
    "max_tokens": self._settings.chat.max_tokens,
    "num_ctx": self._settings.chat.num_ctx,
}
async for chunk in self._provider.stream_chat(messages=self.messages, tools=tools, **params):
    if chunk.content:
        yield ContentChunk(content=chunk.content)
    if chunk.tool_calls:
        # existing tool-call handling — adapt field names: chunk.tool_calls is list[dict]
        ...
```

Keep the existing tool-call accumulation logic, but source the data from `chunk.tool_calls` instead of the raw OpenAI stream objects.

- [ ] **Step 4: Replace references to `DEFAULT_SYSTEM_PROMPT`**

Wherever `chat.py` reads `DEFAULT_SYSTEM_PROMPT` to seed the first message, change to `self._settings.chat.system_prompt`.

- [ ] **Step 5: Replace references to `MAX_TOOL_ITERATIONS` and `COMPACTION_THRESHOLD`**

Inside the chat loop where the iteration limit is checked:

```python
if iteration >= self._settings.agent.max_tool_iterations:
    break
```

Compaction threshold:

```python
if usage_ratio >= self._settings.agent.compaction_threshold:
    self.compact()
```

- [ ] **Step 6: Run existing tests**

Run: `pytest tests/test_imports.py -v`
Expected: PASS (imports still work).

- [ ] **Step 7: Manual smoke test**

Run: `python -m phanos serve` in one shell, then open `http://localhost:8000` and send one message. Verify the response streams as before.

- [ ] **Step 8: Commit**

```bash
git add src/phanos/chat.py
git commit -m "refactor(chat): read from Settings and use LLMProvider"
```

---

## Task 7: Rewire `browser_agent.py` to read from settings

**Files:**
- Modify: `src/phanos/browser_agent.py`

- [ ] **Step 1: Replace hard-coded browser config with settings reads**

In `run_browser_task`, near the top, replace:

```python
from phanos.config import BROWSER_MODEL, OPENAI_API_KEY
```

with:

```python
from phanos.settings import get_settings
```

And inside the function:

```python
s = get_settings()
model = s.browser.model
api_key = s.api_keys.openai  # browser currently uses OpenAI via browser-use
headless = s.browser.headless
max_steps = s.browser.max_steps
max_actions = s.browser.max_actions_per_step
```

- [ ] **Step 2: Use these values in the existing calls**

Replace `BROWSER_MODEL` with `model`, `OPENAI_API_KEY` with `api_key`. Replace the hard-coded `max_actions_per_step=4` with `max_actions`, and `max_steps=25` with `max_steps`. Pass `headless` through to `_start_chrome` (add a parameter to that helper).

- [ ] **Step 3: Smoke test**

Run the server, trigger a browser delegation, verify the browser session still starts.

- [ ] **Step 4: Commit**

```bash
git add src/phanos/browser_agent.py
git commit -m "refactor(browser): read from Settings"
```

---

## Task 8: Settings HTTP endpoints (read / write / masked keys)

**Files:**
- Modify: `src/phanos/web/app.py`
- Create: `tests/test_settings_api.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_settings_api.py
from fastapi.testclient import TestClient
from phanos.web.app import app
from phanos.settings import set_global, Settings


def test_get_settings_masks_keys():
    s = Settings()
    s.api_keys.openai = "sk-abcdef1234567890"
    set_global(s)
    client = TestClient(app)
    r = client.get("/api/settings")
    assert r.status_code == 200
    body = r.json()
    assert body["api_keys"]["openai"]["set"] is True
    assert "sk-" in body["api_keys"]["openai"]["preview"]
    assert "abcdef1234567890" not in body["api_keys"]["openai"]["preview"]


def test_post_patch_updates_setting():
    s = Settings()
    set_global(s)
    client = TestClient(app)
    r = client.post("/api/settings", json={"chat": {"temperature": 0.2}})
    assert r.status_code == 200
    from phanos.settings import get_settings
    assert get_settings().chat.temperature == 0.2
```

- [ ] **Step 2: Run test, verify failure**

Run: `pytest tests/test_settings_api.py -v`
Expected: FAIL — endpoints missing.

- [ ] **Step 3: Add endpoints to `src/phanos/web/app.py`**

Add near the other endpoint definitions:

```python
from phanos.settings import get_settings, save_settings, load_settings, set_global


def _mask_key(key: str) -> dict:
    if not key:
        return {"set": False, "preview": ""}
    tail = key[-4:] if len(key) >= 4 else "••••"
    return {"set": True, "preview": f"{key[:3]}•••••{tail}"}


@app.get("/api/settings")
async def api_get_settings():
    s = get_settings()
    body = s.to_dict()
    body["api_keys"] = {
        "openai": _mask_key(s.api_keys.openai),
        "anthropic": _mask_key(s.api_keys.anthropic),
        "gemini": _mask_key(s.api_keys.gemini),
        "ollama_url": s.api_keys.ollama_url,
    }
    return body


@app.post("/api/settings")
async def api_post_settings(patch: dict):
    s = get_settings()
    for section in ("chat", "agent", "browser", "mcp", "api_keys"):
        data = patch.get(section)
        if not isinstance(data, dict):
            continue
        target = getattr(s, section)
        for k, v in data.items():
            # ignore masked placeholder keys (preview strings for API keys)
            if section == "api_keys" and isinstance(v, dict):
                continue
            if hasattr(target, k):
                setattr(target, k, v)
    if "active_preset" in patch:
        s.active_preset = patch["active_preset"]
    save_settings(s)
    s.notify()
    return await api_get_settings()
```

- [ ] **Step 4: Run tests**

Run: `pytest tests/test_settings_api.py -v`
Expected: PASS (2 tests)

- [ ] **Step 5: Commit**

```bash
git add src/phanos/web/app.py tests/test_settings_api.py
git commit -m "feat(api): add GET/POST /api/settings with key masking"
```

---

## Task 9: Ollama model discovery + provider test endpoints

**Files:**
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Add the discovery endpoint**

```python
import httpx

@app.get("/api/models/ollama")
async def api_ollama_models():
    s = get_settings()
    base = s.api_keys.ollama_url.rstrip("/").removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(f"{base}/api/tags")
            r.raise_for_status()
            data = r.json()
            return {"models": [m["name"] for m in data.get("models", [])], "error": None}
    except Exception as e:
        return {"models": [], "error": str(e)}
```

- [ ] **Step 2: Add the test-connection endpoint**

```python
@app.post("/api/settings/test-connection")
async def api_test_connection(body: dict):
    provider = body.get("provider")
    s = get_settings()
    try:
        if provider == "ollama":
            async with httpx.AsyncClient(timeout=3.0) as c:
                r = await c.get(s.api_keys.ollama_url.rstrip("/").removesuffix("/v1") + "/api/tags")
                r.raise_for_status()
        elif provider == "openai":
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=s.api_keys.openai)
            await client.models.list()
        elif provider == "anthropic":
            from anthropic import AsyncAnthropic
            client = AsyncAnthropic(api_key=s.api_keys.anthropic)
            await client.models.list()
        elif provider == "gemini":
            from google import genai
            client = genai.Client(api_key=s.api_keys.gemini)
            await client.aio.models.list()
        else:
            return {"ok": False, "error": f"Unknown provider: {provider}"}
        return {"ok": True, "error": None}
    except Exception as e:
        return {"ok": False, "error": str(e)}
```

- [ ] **Step 3: Manual test**

Run: `python -m phanos serve`
Test: `curl http://localhost:8000/api/models/ollama`
Expected: JSON with `models` array populated from local Ollama.

- [ ] **Step 4: Commit**

```bash
git add src/phanos/web/app.py
git commit -m "feat(api): add Ollama model discovery and test-connection endpoints"
```

---

## Task 10: MCP enable/disable wiring

**Files:**
- Modify: `src/phanos/mcp_bridge.py`
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Add an `enabled_servers` filter to `MCPBridge.connect`**

In `mcp_bridge.py`, change `connect` to accept an `enabled: set[str] | None = None` parameter. Inside the loop, skip any server whose name is not in `enabled` (when provided).

```python
async def connect(self, config_path: Path = DEFAULT_CONFIG_PATH, enabled: set[str] | None = None) -> None:
    ...
    for name, server_conf in servers.items():
        if enabled is not None and name not in enabled:
            continue
        try:
            await self._connect_stdio(name, server_conf)
            ...
```

- [ ] **Step 2: Add `reconnect()` method**

```python
async def reconnect(self, enabled: set[str]) -> None:
    await self.disconnect()
    await self.connect(enabled=enabled)
```

(If `disconnect()` doesn't exist, implement a simple version that unwinds `self._contexts` and clears `_sessions` / `_tools`.)

- [ ] **Step 3: Wire into settings endpoint**

In `web/app.py`, where the MCP bridge is constructed (search for `MCPBridge`), pass `enabled=set(s.mcp.enabled)` on initial connect. After `save_settings(s)` in `api_post_settings`, add:

```python
await app.state.mcp.reconnect(set(s.mcp.enabled))
```

(Assume the bridge is stored on `app.state.mcp` during startup — update startup code accordingly if it's currently a module-level global.)

- [ ] **Step 4: Add list endpoint**

```python
@app.get("/api/mcp/servers")
async def api_mcp_servers():
    import json
    from pathlib import Path
    config_path = Path("mcp_servers.json")
    if not config_path.exists():
        return {"servers": []}
    raw = json.loads(config_path.read_text())
    all_names = list(raw.get("mcpServers", {}).keys())
    s = get_settings()
    return {
        "servers": [
            {"name": n, "enabled": n in s.mcp.enabled}
            for n in all_names
        ]
    }
```

- [ ] **Step 5: Manual test**

Start server, `curl http://localhost:8000/api/mcp/servers`. Disable one via POST, verify the bridge reconnects (check logs).

- [ ] **Step 6: Commit**

```bash
git add src/phanos/mcp_bridge.py src/phanos/web/app.py
git commit -m "feat(mcp): enable/disable servers via settings with hot reconnect"
```

---

## Task 11: shadcn primitives (slider, input, textarea, switch, select)

**Files:**
- Create: `frontend/src/components/ui/slider.tsx`
- Create: `frontend/src/components/ui/input.tsx`
- Create: `frontend/src/components/ui/textarea.tsx`
- Create: `frontend/src/components/ui/switch.tsx`
- Create: `frontend/src/components/ui/select.tsx`

- [ ] **Step 1: Install Radix deps**

```bash
cd frontend
npm install @radix-ui/react-slider @radix-ui/react-switch @radix-ui/react-select
```

- [ ] **Step 2: Add `frontend/src/components/ui/input.tsx`**

```tsx
import * as React from "react";
import { cn } from "@/lib/utils";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(
  ({ className, ...props }, ref) => (
    <input
      ref={ref}
      className={cn(
        "flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  ),
);
Input.displayName = "Input";
```

- [ ] **Step 3: Add `frontend/src/components/ui/textarea.tsx`**

```tsx
import * as React from "react";
import { cn } from "@/lib/utils";

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(
  ({ className, ...props }, ref) => (
    <textarea
      ref={ref}
      className={cn(
        "flex min-h-[80px] w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  ),
);
Textarea.displayName = "Textarea";
```

- [ ] **Step 4: Add `frontend/src/components/ui/slider.tsx`**

```tsx
import * as React from "react";
import * as SliderPrimitive from "@radix-ui/react-slider";
import { cn } from "@/lib/utils";

export const Slider = React.forwardRef<
  React.ElementRef<typeof SliderPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SliderPrimitive.Root>
>(({ className, ...props }, ref) => (
  <SliderPrimitive.Root
    ref={ref}
    className={cn("relative flex w-full touch-none select-none items-center", className)}
    {...props}
  >
    <SliderPrimitive.Track className="relative h-1.5 w-full grow overflow-hidden rounded-full bg-muted">
      <SliderPrimitive.Range className="absolute h-full bg-brand" />
    </SliderPrimitive.Track>
    <SliderPrimitive.Thumb className="block h-4 w-4 rounded-full border border-brand/60 bg-background shadow transition-colors focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:opacity-50" />
  </SliderPrimitive.Root>
));
Slider.displayName = SliderPrimitive.Root.displayName;
```

- [ ] **Step 5: Add `frontend/src/components/ui/switch.tsx`**

```tsx
import * as React from "react";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "@/lib/utils";

export const Switch = React.forwardRef<
  React.ElementRef<typeof SwitchPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof SwitchPrimitive.Root>
>(({ className, ...props }, ref) => (
  <SwitchPrimitive.Root
    ref={ref}
    className={cn(
      "peer inline-flex h-5 w-9 shrink-0 cursor-pointer items-center rounded-full border-2 border-transparent transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50 data-[state=checked]:bg-brand data-[state=unchecked]:bg-muted",
      className,
    )}
    {...props}
  >
    <SwitchPrimitive.Thumb className="pointer-events-none block h-4 w-4 rounded-full bg-background shadow-lg ring-0 transition-transform data-[state=checked]:translate-x-4 data-[state=unchecked]:translate-x-0" />
  </SwitchPrimitive.Root>
));
Switch.displayName = SwitchPrimitive.Root.displayName;
```

- [ ] **Step 6: Add `frontend/src/components/ui/select.tsx`**

```tsx
import * as React from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export const Select = SelectPrimitive.Root;
export const SelectValue = SelectPrimitive.Value;

export const SelectTrigger = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Trigger>
>(({ className, children, ...props }, ref) => (
  <SelectPrimitive.Trigger
    ref={ref}
    className={cn(
      "flex h-9 w-full items-center justify-between rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus:outline-none focus:ring-1 focus:ring-ring disabled:cursor-not-allowed disabled:opacity-50",
      className,
    )}
    {...props}
  >
    {children}
    <SelectPrimitive.Icon asChild>
      <ChevronDown className="h-4 w-4 opacity-50" />
    </SelectPrimitive.Icon>
  </SelectPrimitive.Trigger>
));
SelectTrigger.displayName = SelectPrimitive.Trigger.displayName;

export const SelectContent = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Content>
>(({ className, children, position = "popper", ...props }, ref) => (
  <SelectPrimitive.Portal>
    <SelectPrimitive.Content
      ref={ref}
      position={position}
      className={cn(
        "relative z-50 max-h-96 min-w-[8rem] overflow-hidden rounded-md border bg-popover text-popover-foreground shadow-md",
        className,
      )}
      {...props}
    >
      <SelectPrimitive.Viewport className="p-1">{children}</SelectPrimitive.Viewport>
    </SelectPrimitive.Content>
  </SelectPrimitive.Portal>
));
SelectContent.displayName = SelectPrimitive.Content.displayName;

export const SelectItem = React.forwardRef<
  React.ElementRef<typeof SelectPrimitive.Item>,
  React.ComponentPropsWithoutRef<typeof SelectPrimitive.Item>
>(({ className, children, ...props }, ref) => (
  <SelectPrimitive.Item
    ref={ref}
    className={cn(
      "relative flex w-full cursor-default select-none items-center rounded-sm py-1.5 pl-8 pr-2 text-sm outline-none focus:bg-accent focus:text-accent-foreground",
      className,
    )}
    {...props}
  >
    <span className="absolute left-2 flex h-3.5 w-3.5 items-center justify-center">
      <SelectPrimitive.ItemIndicator>
        <Check className="h-4 w-4" />
      </SelectPrimitive.ItemIndicator>
    </span>
    <SelectPrimitive.ItemText>{children}</SelectPrimitive.ItemText>
  </SelectPrimitive.Item>
));
SelectItem.displayName = SelectPrimitive.Item.displayName;
```

- [ ] **Step 7: Verify build**

Run: `cd frontend && npm run build`
Expected: builds without errors.

- [ ] **Step 8: Commit**

```bash
git add frontend/package.json frontend/package-lock.json frontend/src/components/ui/
git commit -m "chore(ui): add shadcn slider/input/textarea/switch/select primitives"
```

---

## Task 12: Field primitives for settings forms

**Files:**
- Create: `frontend/src/components/settings/fields/SliderField.tsx`
- Create: `frontend/src/components/settings/fields/NumberField.tsx`
- Create: `frontend/src/components/settings/fields/TextField.tsx`
- Create: `frontend/src/components/settings/fields/TextareaField.tsx`
- Create: `frontend/src/components/settings/fields/ToggleField.tsx`
- Create: `frontend/src/components/settings/fields/SelectField.tsx`
- Create: `frontend/src/components/settings/fields/SecretField.tsx`

- [ ] **Step 1: Create a shared `FieldRow` wrapper inline in each file**

Each field follows this pattern (showing `SliderField.tsx` as the template — adapt for the others):

```tsx
// SliderField.tsx
import { Slider } from "@/components/ui/slider";

type Props = {
  label: string;
  hint?: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
};

export function SliderField({ label, hint, value, min, max, step, onChange }: Props) {
  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between">
        <label className="text-sm font-medium">{label}</label>
        <span className="text-sm tabular-nums text-muted-foreground">{value.toFixed(2)}</span>
      </div>
      <Slider
        value={[value]}
        min={min}
        max={max}
        step={step}
        onValueChange={(v) => onChange(v[0])}
      />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 2: `NumberField.tsx`**

```tsx
import { Input } from "@/components/ui/input";

type Props = {
  label: string;
  hint?: string;
  value: number;
  min?: number;
  max?: number;
  step?: number;
  onChange: (v: number) => void;
};

export function NumberField({ label, hint, value, min, max, step = 1, onChange }: Props) {
  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <Input
        type="number"
        value={value}
        min={min}
        max={max}
        step={step}
        onChange={(e) => onChange(Number(e.target.value))}
      />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 3: `TextField.tsx`**

```tsx
import { Input } from "@/components/ui/input";

type Props = {
  label: string;
  hint?: string;
  value: string;
  placeholder?: string;
  onChange: (v: string) => void;
};

export function TextField({ label, hint, value, placeholder, onChange }: Props) {
  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <Input value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value)} />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 4: `TextareaField.tsx`**

```tsx
import { Textarea } from "@/components/ui/textarea";

type Props = {
  label: string;
  hint?: string;
  value: string;
  rows?: number;
  onChange: (v: string) => void;
};

export function TextareaField({ label, hint, value, rows = 8, onChange }: Props) {
  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <Textarea value={value} rows={rows} onChange={(e) => onChange(e.target.value)} />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 5: `ToggleField.tsx`**

```tsx
import { Switch } from "@/components/ui/switch";

type Props = {
  label: string;
  hint?: string;
  value: boolean;
  onChange: (v: boolean) => void;
};

export function ToggleField({ label, hint, value, onChange }: Props) {
  return (
    <div className="flex items-center justify-between space-x-4">
      <div className="space-y-0.5">
        <label className="text-sm font-medium">{label}</label>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
      <Switch checked={value} onCheckedChange={onChange} />
    </div>
  );
}
```

- [ ] **Step 6: `SelectField.tsx`**

```tsx
import { Select, SelectTrigger, SelectValue, SelectContent, SelectItem } from "@/components/ui/select";

type Option = { value: string; label: string };

type Props = {
  label: string;
  hint?: string;
  value: string;
  options: Option[];
  onChange: (v: string) => void;
};

export function SelectField({ label, hint, value, options, onChange }: Props) {
  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>{o.label}</SelectItem>
          ))}
        </SelectContent>
      </Select>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 7: `SecretField.tsx`**

```tsx
import { useState } from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Eye, EyeOff, X } from "lucide-react";

type Props = {
  label: string;
  hint?: string;
  preview: string;         // masked preview from backend, e.g. "sk-•••••abcd"
  isSet: boolean;
  onChange: (v: string) => void;  // called with the raw new value
  onClear: () => void;
};

export function SecretField({ label, hint, preview, isSet, onChange, onClear }: Props) {
  const [reveal, setReveal] = useState(false);
  const [draft, setDraft] = useState("");

  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <div className="flex items-center gap-2">
        <Input
          type={reveal ? "text" : "password"}
          placeholder={isSet ? preview : "not set"}
          value={draft}
          onChange={(e) => { setDraft(e.target.value); onChange(e.target.value); }}
        />
        <Button type="button" variant="outline" size="icon" onClick={() => setReveal(!reveal)}>
          {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </Button>
        {isSet && (
          <Button type="button" variant="outline" size="icon" onClick={onClear}>
            <X className="h-4 w-4" />
          </Button>
        )}
      </div>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 8: Verify build**

Run: `cd frontend && npm run build`
Expected: PASS.

- [ ] **Step 9: Commit**

```bash
git add frontend/src/components/settings/fields/
git commit -m "feat(settings): add reusable form field primitives"
```

---

## Task 13: `useSettings` hook

**Files:**
- Create: `frontend/src/hooks/useSettings.ts`

- [ ] **Step 1: Implement**

```typescript
import { useCallback, useEffect, useRef, useState } from "react";

export type SettingsState = {
  chat: {
    provider: string;
    model: string;
    custom_model: string;
    temperature: number;
    top_p: number;
    max_tokens: number;
    num_ctx: number;
    system_prompt: string;
    thinking_enabled: boolean;
  };
  agent: { max_tool_iterations: number; compaction_threshold: number };
  browser: {
    provider: string;
    model: string;
    headless: boolean;
    max_actions_per_step: number;
    max_steps: number;
  };
  mcp: { enabled: string[] };
  api_keys: {
    openai: { set: boolean; preview: string };
    anthropic: { set: boolean; preview: string };
    gemini: { set: boolean; preview: string };
    ollama_url: string;
  };
  active_preset: string;
};

export function useSettings() {
  const [state, setState] = useState<SettingsState | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const originalRef = useRef<SettingsState | null>(null);

  const load = useCallback(async () => {
    const r = await fetch("/api/settings");
    const data = await r.json();
    setState(data);
    originalRef.current = JSON.parse(JSON.stringify(data));
    setDirty(false);
  }, []);

  useEffect(() => { void load(); }, [load]);

  const patch = useCallback((p: Partial<SettingsState>) => {
    setState((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...p };
      for (const key of Object.keys(p) as (keyof SettingsState)[]) {
        const v = p[key];
        if (v && typeof v === "object" && !Array.isArray(v)) {
          (next as any)[key] = { ...(prev as any)[key], ...v };
        }
      }
      return next;
    });
    setDirty(true);
  }, []);

  const save = useCallback(async () => {
    if (!state) return;
    setSaving(true);
    try {
      const r = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state),
      });
      const data = await r.json();
      setState(data);
      originalRef.current = JSON.parse(JSON.stringify(data));
      setDirty(false);
    } finally {
      setSaving(false);
    }
  }, [state]);

  const reset = useCallback(() => {
    if (originalRef.current) {
      setState(JSON.parse(JSON.stringify(originalRef.current)));
      setDirty(false);
    }
  }, []);

  return { state, dirty, saving, patch, save, reset, reload: load };
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/src/hooks/useSettings.ts
git commit -m "feat(settings): add useSettings hook with dirty tracking"
```

---

## Task 14: Settings page shell

**Files:**
- Create: `frontend/src/components/settings/SettingsPage.tsx`

- [ ] **Step 1: Implement**

```tsx
import { useEffect, useState } from "react";
import { ArrowLeft, Save, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useSettings } from "@/hooks/useSettings";
import { ChatModelSection } from "./sections/ChatModelSection";
import { GenerationSection } from "./sections/GenerationSection";
import { SystemPromptSection } from "./sections/SystemPromptSection";
import { AgentSection } from "./sections/AgentSection";
import { BrowserSection } from "./sections/BrowserSection";
import { McpSection } from "./sections/McpSection";
import { ApiKeysSection } from "./sections/ApiKeysSection";
import { PresetsSection } from "./sections/PresetsSection";

const SECTIONS = [
  { id: "chat-model", label: "Chat Model" },
  { id: "generation", label: "Generation" },
  { id: "system-prompt", label: "System Prompt" },
  { id: "agent", label: "Agent" },
  { id: "browser", label: "Browser" },
  { id: "mcp", label: "MCP Servers" },
  { id: "api-keys", label: "API Keys" },
  { id: "presets", label: "Presets" },
];

export function SettingsPage() {
  const { state, dirty, saving, patch, save, reset } = useSettings();
  const [active, setActive] = useState("chat-model");

  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActive(entry.target.id);
        }
      },
      { rootMargin: "-40% 0px -55% 0px" },
    );
    SECTIONS.forEach(({ id }) => {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [state]);

  useEffect(() => {
    const beforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty]);

  if (!state) return <div className="p-8 text-sm text-muted-foreground">Loading settings…</div>;

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="sticky top-0 z-20 flex items-center gap-3 border-b bg-background/95 px-4 py-3 backdrop-blur">
        <a href="#/" className="rounded p-1 hover:bg-muted">
          <ArrowLeft className="h-4 w-4" />
        </a>
        <h1 className="flex-1 text-sm font-semibold">Settings</h1>
        {dirty && <Badge variant="secondary">Unsaved changes</Badge>}
        <Button variant="outline" size="sm" onClick={reset} disabled={!dirty || saving}>
          <RotateCcw className="mr-1 h-3 w-3" /> Reset
        </Button>
        <Button size="sm" onClick={save} disabled={!dirty || saving}>
          <Save className="mr-1 h-3 w-3" /> {saving ? "Saving…" : "Save"}
        </Button>
      </header>

      <div className="flex flex-1">
        <aside className="hidden w-56 shrink-0 border-r p-4 md:block">
          <nav className="space-y-1">
            {SECTIONS.map(({ id, label }) => (
              <a
                key={id}
                href={`#/settings#${id}`}
                onClick={(e) => {
                  e.preventDefault();
                  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className={`block rounded px-3 py-1.5 text-sm transition-colors ${
                  active === id ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </a>
            ))}
          </nav>
        </aside>

        <main className="flex-1 space-y-8 p-6 max-w-3xl">
          <section id="chat-model"><ChatModelSection state={state} patch={patch} /></section>
          <section id="generation"><GenerationSection state={state} patch={patch} /></section>
          <section id="system-prompt"><SystemPromptSection state={state} patch={patch} /></section>
          <section id="agent"><AgentSection state={state} patch={patch} /></section>
          <section id="browser"><BrowserSection state={state} patch={patch} /></section>
          <section id="mcp"><McpSection state={state} patch={patch} /></section>
          <section id="api-keys"><ApiKeysSection state={state} patch={patch} /></section>
          <section id="presets"><PresetsSection state={state} patch={patch} /></section>
        </main>
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Commit (sections referenced don't exist yet — expected)**

```bash
git add frontend/src/components/settings/SettingsPage.tsx
git commit -m "feat(settings): add settings page shell with sidebar nav"
```

---

## Task 15: Chat Model section

**Files:**
- Create: `frontend/src/components/settings/sections/ChatModelSection.tsx`

- [ ] **Step 1: Implement**

```tsx
import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { SelectField } from "../fields/SelectField";
import { TextField } from "../fields/TextField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = {
  state: SettingsState;
  patch: (p: Partial<SettingsState>) => void;
};

const PROVIDER_OPTIONS = [
  { value: "ollama", label: "Ollama (local)" },
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "gemini", label: "Google Gemini" },
];

const STATIC_MODELS: Record<string, { value: string; label: string }[]> = {
  openai: [
    { value: "gpt-4o", label: "gpt-4o" },
    { value: "gpt-4o-mini", label: "gpt-4o-mini" },
    { value: "o1", label: "o1" },
  ],
  anthropic: [
    { value: "claude-opus-4-5", label: "Claude Opus 4.5" },
    { value: "claude-sonnet-4-5", label: "Claude Sonnet 4.5" },
    { value: "claude-haiku-4-5", label: "Claude Haiku 4.5" },
  ],
  gemini: [
    { value: "gemini-2.0-flash", label: "Gemini 2.0 Flash" },
    { value: "gemini-2.0-pro", label: "Gemini 2.0 Pro" },
  ],
};

export function ChatModelSection({ state, patch }: Props) {
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);

  useEffect(() => {
    if (state.chat.provider !== "ollama") return;
    void fetch("/api/models/ollama").then(r => r.json()).then(d => setOllamaModels(d.models || []));
  }, [state.chat.provider, state.api_keys.ollama_url]);

  const modelOptions =
    state.chat.provider === "ollama"
      ? ollamaModels.map(m => ({ value: m, label: m }))
      : STATIC_MODELS[state.chat.provider] || [];

  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Chat Model</h2>
        <p className="text-xs text-muted-foreground">Which model handles your main conversation.</p>
      </div>

      <SelectField
        label="Provider"
        value={state.chat.provider}
        options={PROVIDER_OPTIONS}
        onChange={(v) => patch({ chat: { ...state.chat, provider: v } })}
        hint="Ollama runs locally. Others need API keys."
      />

      {modelOptions.length > 0 && (
        <SelectField
          label="Model"
          value={state.chat.model}
          options={modelOptions}
          onChange={(v) => patch({ chat: { ...state.chat, model: v } })}
          hint={state.chat.provider === "ollama" ? "Auto-discovered from your Ollama instance." : "Pick from curated presets or use Custom below."}
        />
      )}

      <TextField
        label="Custom model ID"
        hint="Overrides the dropdown if set. Useful for experimental models."
        value={state.chat.custom_model}
        placeholder="e.g. llama3.3:70b"
        onChange={(v) => patch({ chat: { ...state.chat, custom_model: v } })}
      />
    </Card>
  );
}
```

- [ ] **Step 2: Commit**

```bash
git add frontend/src/components/settings/sections/ChatModelSection.tsx
git commit -m "feat(settings): add Chat Model section with provider-aware model list"
```

---

## Task 16: Generation, System Prompt, Agent, Browser sections

**Files:**
- Create: `frontend/src/components/settings/sections/GenerationSection.tsx`
- Create: `frontend/src/components/settings/sections/SystemPromptSection.tsx`
- Create: `frontend/src/components/settings/sections/AgentSection.tsx`
- Create: `frontend/src/components/settings/sections/BrowserSection.tsx`

- [ ] **Step 1: `GenerationSection.tsx`**

```tsx
import { Card } from "@/components/ui/card";
import { SliderField } from "../fields/SliderField";
import { NumberField } from "../fields/NumberField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function GenerationSection({ state, patch }: Props) {
  const update = (k: string, v: number) => patch({ chat: { ...state.chat, [k]: v } });
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Generation</h2>
        <p className="text-xs text-muted-foreground">Controls how the model samples responses.</p>
      </div>
      <SliderField label="Temperature" value={state.chat.temperature} min={0} max={2} step={0.05}
        hint="Higher = more creative, less focused."
        onChange={(v) => update("temperature", v)} />
      <SliderField label="Top-p" value={state.chat.top_p} min={0} max={1} step={0.05}
        hint="Nucleus sampling cutoff. 1.0 = consider everything."
        onChange={(v) => update("top_p", v)} />
      <NumberField label="Max tokens" value={state.chat.max_tokens} min={256} max={32768} step={256}
        hint="Upper bound on response length."
        onChange={(v) => update("max_tokens", v)} />
      <NumberField label="Context window (num_ctx)" value={state.chat.num_ctx} min={2048} max={131072} step={1024}
        hint="Total tokens the model sees (Ollama only)."
        onChange={(v) => update("num_ctx", v)} />
    </Card>
  );
}
```

- [ ] **Step 2: `SystemPromptSection.tsx`**

```tsx
import { Card } from "@/components/ui/card";
import { TextareaField } from "../fields/TextareaField";
import { ToggleField } from "../fields/ToggleField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function SystemPromptSection({ state, patch }: Props) {
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">System Prompt</h2>
        <p className="text-xs text-muted-foreground">The instructions the assistant receives on every turn.</p>
      </div>
      <TextareaField label="Prompt" rows={16} value={state.chat.system_prompt}
        onChange={(v) => patch({ chat: { ...state.chat, system_prompt: v } })}
        hint="This replaces the default Phanos prompt entirely." />
      <ToggleField label="Thinking enabled" value={state.chat.thinking_enabled}
        hint="Show the model's step-by-step reasoning when supported."
        onChange={(v) => patch({ chat: { ...state.chat, thinking_enabled: v } })} />
    </Card>
  );
}
```

- [ ] **Step 3: `AgentSection.tsx`**

```tsx
import { Card } from "@/components/ui/card";
import { NumberField } from "../fields/NumberField";
import { SliderField } from "../fields/SliderField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function AgentSection({ state, patch }: Props) {
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Agent Behavior</h2>
        <p className="text-xs text-muted-foreground">How the coordinator delegates and manages context.</p>
      </div>
      <NumberField label="Max tool iterations" value={state.agent.max_tool_iterations} min={1} max={50}
        hint="How many tool-call rounds per message before giving up."
        onChange={(v) => patch({ agent: { ...state.agent, max_tool_iterations: v } })} />
      <SliderField label="Compaction threshold" value={state.agent.compaction_threshold} min={0.3} max={0.95} step={0.05}
        hint="When context usage crosses this, old messages are compacted."
        onChange={(v) => patch({ agent: { ...state.agent, compaction_threshold: v } })} />
    </Card>
  );
}
```

- [ ] **Step 4: `BrowserSection.tsx`**

```tsx
import { Card } from "@/components/ui/card";
import { SelectField } from "../fields/SelectField";
import { NumberField } from "../fields/NumberField";
import { ToggleField } from "../fields/ToggleField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

const BROWSER_MODELS = [
  { value: "gpt-4o", label: "gpt-4o" },
  { value: "gpt-4o-mini", label: "gpt-4o-mini" },
];

export function BrowserSection({ state, patch }: Props) {
  const up = (k: string, v: any) => patch({ browser: { ...state.browser, [k]: v } });
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Browser Sub-Agent</h2>
        <p className="text-xs text-muted-foreground">The headless browser used for delegated web tasks.</p>
      </div>
      <SelectField label="Model" value={state.browser.model} options={BROWSER_MODELS}
        hint="Runs via OpenAI — structured output is required for reliable tool use."
        onChange={(v) => up("model", v)} />
      <ToggleField label="Headless" value={state.browser.headless}
        hint="Turn off only for debugging."
        onChange={(v) => up("headless", v)} />
      <NumberField label="Max actions per step" value={state.browser.max_actions_per_step} min={1} max={10}
        onChange={(v) => up("max_actions_per_step", v)} />
      <NumberField label="Max steps" value={state.browser.max_steps} min={1} max={100}
        onChange={(v) => up("max_steps", v)} />
    </Card>
  );
}
```

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/settings/sections/
git commit -m "feat(settings): add generation, system prompt, agent, browser sections"
```

---

## Task 17: MCP, API Keys, Presets sections

**Files:**
- Create: `frontend/src/components/settings/sections/McpSection.tsx`
- Create: `frontend/src/components/settings/sections/ApiKeysSection.tsx`
- Create: `frontend/src/components/settings/sections/PresetsSection.tsx`

- [ ] **Step 1: `McpSection.tsx`**

```tsx
import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function McpSection({ state, patch }: Props) {
  const [servers, setServers] = useState<{ name: string; enabled: boolean }[]>([]);

  useEffect(() => {
    void fetch("/api/mcp/servers").then(r => r.json()).then(d => setServers(d.servers || []));
  }, []);

  const toggle = (name: string, on: boolean) => {
    const next = on
      ? [...state.mcp.enabled, name]
      : state.mcp.enabled.filter((n) => n !== name);
    patch({ mcp: { enabled: next } });
  };

  return (
    <Card className="p-6 space-y-4">
      <div>
        <h2 className="text-base font-semibold">MCP Servers</h2>
        <p className="text-xs text-muted-foreground">Enable or disable individual tool servers.</p>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {servers.map(({ name }) => (
          <div key={name} className="flex items-center justify-between rounded border px-3 py-2">
            <span className="text-sm font-mono">{name}</span>
            <Switch
              checked={state.mcp.enabled.includes(name)}
              onCheckedChange={(on) => toggle(name, on)}
            />
          </div>
        ))}
      </div>
    </Card>
  );
}
```

- [ ] **Step 2: `ApiKeysSection.tsx`**

```tsx
import { useState } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { SecretField } from "../fields/SecretField";
import { TextField } from "../fields/TextField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

async function testConn(provider: string) {
  const r = await fetch("/api/settings/test-connection", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider }),
  });
  return r.json() as Promise<{ ok: boolean; error: string | null }>;
}

export function ApiKeysSection({ state, patch }: Props) {
  const [status, setStatus] = useState<Record<string, string>>({});

  const setKey = (which: "openai" | "anthropic" | "gemini", value: string) => {
    // sending raw string via patch — backend differentiates raw vs masked object
    patch({ api_keys: { ...state.api_keys, [which]: value as any } });
  };

  const check = async (p: string) => {
    setStatus((s) => ({ ...s, [p]: "checking…" }));
    const res = await testConn(p);
    setStatus((s) => ({ ...s, [p]: res.ok ? "✓ connected" : `✗ ${res.error}` }));
  };

  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">API Keys</h2>
        <p className="text-xs text-muted-foreground">Stored in data/settings.json. Local only.</p>
      </div>

      {(["openai", "anthropic", "gemini"] as const).map((p) => (
        <div key={p} className="space-y-2">
          <SecretField
            label={`${p[0].toUpperCase() + p.slice(1)} API key`}
            preview={state.api_keys[p].preview}
            isSet={state.api_keys[p].set}
            onChange={(v) => setKey(p, v)}
            onClear={() => setKey(p, "")}
          />
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => check(p)}>Test connection</Button>
            {status[p] && <span className="text-xs text-muted-foreground">{status[p]}</span>}
          </div>
        </div>
      ))}

      <TextField
        label="Ollama base URL"
        value={state.api_keys.ollama_url}
        placeholder="http://localhost:11434/v1"
        onChange={(v) => patch({ api_keys: { ...state.api_keys, ollama_url: v } })}
      />
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => check("ollama")}>Test Ollama</Button>
        {status.ollama && <span className="text-xs text-muted-foreground">{status.ollama}</span>}
      </div>
    </Card>
  );
}
```

- [ ] **Step 3: `PresetsSection.tsx`**

```tsx
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

const PRESETS: Record<string, Partial<SettingsState["chat"]> & { label: string }> = {
  default: { label: "Default", provider: "ollama", model: "gemma4:26b", temperature: 0.7 },
  fast:    { label: "Fast (Ollama)", provider: "ollama", model: "qwen3:14b", temperature: 0.5 },
  quality: { label: "Quality (Claude)", provider: "anthropic", model: "claude-opus-4-5", temperature: 0.7 },
  cheap:   { label: "Cheap (gpt-4o-mini)", provider: "openai", model: "gpt-4o-mini", temperature: 0.7 },
};

export function PresetsSection({ state, patch }: Props) {
  const apply = (key: string) => {
    const { label, ...values } = PRESETS[key];
    patch({ chat: { ...state.chat, ...values }, active_preset: key });
  };

  return (
    <Card className="p-6 space-y-4">
      <div>
        <h2 className="text-base font-semibold">Presets</h2>
        <p className="text-xs text-muted-foreground">Quick-swap profiles. Click to populate fields; Save still required.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {Object.entries(PRESETS).map(([key, p]) => (
          <Button
            key={key}
            variant={state.active_preset === key ? "default" : "outline"}
            size="sm"
            onClick={() => apply(key)}
          >
            {p.label}
          </Button>
        ))}
      </div>
    </Card>
  );
}
```

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/settings/sections/
git commit -m "feat(settings): add MCP, API keys, and presets sections"
```

---

## Task 18: Backend accepts raw key strings

**Files:**
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Update `api_post_settings` to handle raw string API keys**

Replace the `api_keys` branch of the patch logic so raw strings (from the frontend) update the real key, while dict shapes (the masked representation when re-posting) are ignored:

```python
if section == "api_keys":
    target = s.api_keys
    for k, v in data.items():
        if k == "ollama_url" and isinstance(v, str):
            target.ollama_url = v
        elif k in ("openai", "anthropic", "gemini") and isinstance(v, str) and v:
            setattr(target, k, v)
    continue  # handled
```

Make sure this runs before the generic section loop (or guard the generic loop from touching `api_keys`).

- [ ] **Step 2: Add a test**

Append to `tests/test_settings_api.py`:

```python
def test_raw_key_string_saves():
    s = Settings()
    set_global(s)
    client = TestClient(app)
    r = client.post("/api/settings", json={"api_keys": {"openai": "sk-new"}})
    assert r.status_code == 200
    from phanos.settings import get_settings
    assert get_settings().api_keys.openai == "sk-new"

def test_masked_key_dict_ignored():
    s = Settings()
    s.api_keys.openai = "sk-original"
    set_global(s)
    client = TestClient(app)
    client.post("/api/settings", json={"api_keys": {"openai": {"set": True, "preview": "sk-•••"}}})
    from phanos.settings import get_settings
    assert get_settings().api_keys.openai == "sk-original"
```

- [ ] **Step 3: Run tests**

Run: `pytest tests/test_settings_api.py -v`
Expected: PASS (4 tests)

- [ ] **Step 4: Commit**

```bash
git add src/phanos/web/app.py tests/test_settings_api.py
git commit -m "feat(api): accept raw API key strings, ignore masked dict shape"
```

---

## Task 19: Add `/#/settings` route and gear icon

**Files:**
- Modify: `frontend/src/App.tsx`
- Modify: `frontend/src/components/chat/ChatView.tsx`

- [ ] **Step 1: Update `App.tsx`**

```tsx
import { useState, useEffect } from "react";
import { ThemeProvider } from "next-themes";
import { ChatView } from "@/components/chat/ChatView";
import { BrowserDebug } from "@/components/BrowserDebug";
import { SettingsPage } from "@/components/settings/SettingsPage";

function App() {
  const [route, setRoute] = useState(window.location.hash);

  useEffect(() => {
    const onHashChange = () => setRoute(window.location.hash);
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  const view = route === "#/browser-debug"
    ? <BrowserDebug />
    : route.startsWith("#/settings")
    ? <SettingsPage />
    : <ChatView />;

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      {view}
    </ThemeProvider>
  );
}

export default App;
```

- [ ] **Step 2: Add gear button to `ChatView.tsx` header**

Find the chat header (the top bar with the Phanos title). Add next to the existing action buttons:

```tsx
import { Settings as SettingsIcon } from "lucide-react";

<a href="#/settings" className="rounded p-1.5 hover:bg-muted" title="Settings">
  <SettingsIcon className="h-4 w-4" />
</a>
```

Place it to the left of any existing icon buttons in the header.

- [ ] **Step 3: Build and smoke test**

Run: `cd frontend && npm run build`
Then: `python -m phanos serve`
Navigate: open `http://localhost:8000`, click the gear icon, verify the settings page loads.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/App.tsx frontend/src/components/chat/ChatView.tsx
git commit -m "feat(settings): add /#/settings route and header gear icon"
```

---

## Task 20: End-to-end verification

- [ ] **Step 1: Start the server**

Run: `python -m phanos serve`

- [ ] **Step 2: Walk through each section**

Open `http://localhost:8000`, click the gear icon:
1. **Chat Model:** switch provider to OpenAI, verify the model dropdown switches to static list
2. **Generation:** move the temperature slider, verify the live value updates, Save enabled
3. **System Prompt:** edit and save, start a new chat, verify the system prompt took effect
4. **Agent:** lower `max_tool_iterations` to 3, save, ask a tool-heavy task, verify it stops at 3
5. **Browser:** toggle headless off, save, trigger a browser delegation, verify Chrome opens visible
6. **MCP Servers:** disable `github`, save, ask the coordinator to list its tools, verify github is gone
7. **API Keys:** enter a fake OpenAI key, click Test Connection, verify red error
8. **Presets:** click "Quality (Claude)", verify fields populate, save, verify next chat uses Claude

- [ ] **Step 3: Verify `data/settings.json` exists and reflects saved state**

Run: `cat data/settings.json`
Expected: JSON with the values you set.

- [ ] **Step 4: Add `data/settings.json` to `.gitignore`**

Append `data/settings.json` to `.gitignore` so local keys never get committed.

- [ ] **Step 5: Commit**

```bash
git add .gitignore
git commit -m "chore: ignore data/settings.json (may contain API keys)"
```

---

## Self-Review Summary

- **Spec coverage:** All eight settings categories (Chat, Generation, System Prompt, Agent, Browser, MCP, API Keys, Presets) have sections. All four providers have adapters. Hot reload, masked keys, test-connection, Ollama discovery, MCP enable/disable — all covered.
- **Placeholder scan:** No TBDs. Every step has either exact code or an exact command. The spec's "slimmed config.py" is implied by Tasks 6/7 (constants are no longer the authoritative source).
- **Type consistency:** `SettingsState` in the frontend matches the backend dataclass field names exactly. `ChatChunk` shape matches across all providers.
- **Known loose ends:**
  - `chat.py` tool-call handling in Task 6 Step 3 says "adapt field names" — the engineer will need to read the existing loop. This is acceptable because the current code is stable and the adaptation is mechanical (replace `tc.function.name` with `tc["name"]` etc.).
  - `ChatView.tsx` header location in Task 19 Step 2 isn't shown verbatim because the file changes with current work; searching for the existing header by inspection is trivial.
