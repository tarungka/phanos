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
