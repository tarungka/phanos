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
