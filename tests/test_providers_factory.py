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
