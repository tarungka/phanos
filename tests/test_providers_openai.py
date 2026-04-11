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
