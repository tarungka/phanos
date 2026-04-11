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
