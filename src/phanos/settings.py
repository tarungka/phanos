"""Runtime-editable settings persisted to data/settings.json."""

from __future__ import annotations

import json
import logging
import os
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
from phanos.paths import SETTINGS_PATH

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS_PATH = SETTINGS_PATH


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
        "brave-search", "sequential-thinking", "slack", "postgres",
    ])


@dataclass
class ApiKeys:
    # Defaults fall back to the matching env var so existing shells "just work"
    # without forcing the user into Settings → API Keys. settings.json always wins.
    openai: str = field(default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""))
    anthropic: str = field(default_factory=lambda: os.environ.get("ANTHROPIC_API_KEY", ""))
    gemini: str = field(default_factory=lambda: os.environ.get("GEMINI_API_KEY", "") or os.environ.get("GOOGLE_API_KEY", ""))
    ollama_url: str = field(default_factory=lambda: os.environ.get("OLLAMA_BASE_URL", OLLAMA_BASE_URL))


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


def _merge_api_keys(target: ApiKeys, data: dict) -> None:
    """Merge api_keys with empty-string-falls-back-to-default semantics.

    A blank string in settings.json means "user hasn't configured this", not
    "user explicitly cleared it" — we still want the env-var default (set in
    the dataclass field default_factory) to win in that case.
    """
    for key, value in data.items():
        if not hasattr(target, key):
            continue
        # Only override the env-var default when settings.json gives us a
        # non-empty value. Empty strings are treated as "use the default".
        if isinstance(value, str) and value == "" and getattr(target, key, ""):
            continue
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

    for section_name in ("chat", "agent", "browser", "mcp"):
        section_data = raw.get(section_name)
        if isinstance(section_data, dict):
            _merge_section(getattr(s, section_name), section_data)
    api_keys_data = raw.get("api_keys")
    if isinstance(api_keys_data, dict):
        _merge_api_keys(s.api_keys, api_keys_data)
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
