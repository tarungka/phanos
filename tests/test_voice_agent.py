"""Tests for ``phanos.voice.agent`` helpers that don't require LiveKit."""

from __future__ import annotations

from types import SimpleNamespace

from phanos.voice.agent import _extract_latest_user_text


def _ctx(items):
    return SimpleNamespace(items=items)


def test_extract_user_text_from_string_content() -> None:
    msgs = [
        SimpleNamespace(role="system", content="you are helpful"),
        SimpleNamespace(role="user", content="hello there"),
    ]
    assert _extract_latest_user_text(_ctx(msgs)) == "hello there"


def test_extract_user_text_from_list_of_strings() -> None:
    msgs = [
        SimpleNamespace(role="user", content=["hi", "world"]),
    ]
    assert _extract_latest_user_text(_ctx(msgs)) == "hi world"


def test_extract_user_text_from_list_of_dicts() -> None:
    msgs = [
        SimpleNamespace(role="user", content=[{"type": "text", "text": "hello"}]),
    ]
    assert _extract_latest_user_text(_ctx(msgs)) == "hello"


def test_extract_user_text_from_list_of_typed_parts() -> None:
    parts = [SimpleNamespace(text="multimodal"), SimpleNamespace(text="message")]
    msgs = [SimpleNamespace(role="user", content=parts)]
    assert _extract_latest_user_text(_ctx(msgs)) == "multimodal message"


def test_extract_returns_most_recent_user_message() -> None:
    msgs = [
        SimpleNamespace(role="user", content="old"),
        SimpleNamespace(role="assistant", content="reply"),
        SimpleNamespace(role="user", content="newest"),
    ]
    assert _extract_latest_user_text(_ctx(msgs)) == "newest"


def test_extract_prefers_text_content_property_when_available() -> None:
    msg = SimpleNamespace(
        role="user",
        text_content="from accessor",
        content=["fallback"],
    )
    assert _extract_latest_user_text(_ctx([msg])) == "from accessor"


def test_extract_returns_empty_when_no_user_message() -> None:
    msgs = [
        SimpleNamespace(role="system", content="sys"),
        SimpleNamespace(role="assistant", content="hi"),
    ]
    assert _extract_latest_user_text(_ctx(msgs)) == ""


def test_extract_handles_empty_chat_ctx() -> None:
    assert _extract_latest_user_text(_ctx([])) == ""
