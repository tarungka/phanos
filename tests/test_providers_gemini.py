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
