"""Tests for ``phanos.voice.registry``."""

from __future__ import annotations

import asyncio

import pytest

from phanos import sessions
from phanos.chat import Chat
from phanos.voice.registry import SessionRegistry, repair_after_cancel


async def test_get_or_create_returns_same_handle() -> None:
    reg = SessionRegistry()
    h1 = await reg.get_or_create("abc", load_from_disk=False)
    h2 = await reg.get_or_create("abc", load_from_disk=False)
    assert h1 is h2


async def test_get_or_create_rehydrates_from_disk(tmp_path, monkeypatch) -> None:
    # Point sessions storage at an isolated tmp dir
    monkeypatch.setattr(sessions, "SESSIONS_DIR", tmp_path)

    s = sessions.create_session(title="t")
    s.messages = [
        {"role": "system", "content": "you are helpful"},
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "hello"},
    ]
    sessions.save_session(s)

    reg = SessionRegistry()
    handle = await reg.get_or_create(s.meta.id, load_from_disk=True)
    assert handle.chat._messages == s.messages


async def test_register_attaches_existing_chat() -> None:
    reg = SessionRegistry()
    chat = Chat()
    handle = await reg.register("xyz", chat)
    assert handle.chat is chat
    again = await reg.get_or_create("xyz", load_from_disk=False)
    assert again is handle


async def test_evict_drops_handle_and_cancels_turn() -> None:
    reg = SessionRegistry()
    handle = await reg.get_or_create("evict-me", load_from_disk=False)

    async def _slow():
        for i in range(100):
            await asyncio.sleep(0.05)
            yield i

    await handle.broadcaster.run_turn(_slow)
    assert handle.broadcaster.is_running

    await reg.evict("evict-me")
    assert reg.get("evict-me") is None
    assert not handle.broadcaster.is_running


def test_repair_after_cancel_appends_placeholder_for_dangling_user_turn() -> None:
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "first reply"},
        {"role": "user", "content": "second — interrupted"},
    ]
    assert repair_after_cancel(msgs) is True
    assert msgs[-1] == {"role": "assistant", "content": "[interrupted]"}


def test_repair_after_cancel_noop_when_assistant_already_replied() -> None:
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "u"},
        {"role": "assistant", "content": "a"},
    ]
    before = list(msgs)
    assert repair_after_cancel(msgs) is False
    assert msgs == before


def test_repair_after_cancel_noop_on_empty() -> None:
    msgs: list[dict] = []
    assert repair_after_cancel(msgs) is False
    assert msgs == []


async def test_turn_lock_serialises_concurrent_send() -> None:
    """Two coroutines both want the lock — second must wait."""
    reg = SessionRegistry()
    handle = await reg.get_or_create("serial", load_from_disk=False)

    order: list[str] = []

    async def turn(label: str) -> None:
        async with handle.turn_lock:
            order.append(f"start-{label}")
            await asyncio.sleep(0.05)
            order.append(f"end-{label}")

    await asyncio.gather(turn("a"), turn("b"))
    # Either a fully precedes b or b fully precedes a, never interleaved.
    assert order in (
        ["start-a", "end-a", "start-b", "end-b"],
        ["start-b", "end-b", "start-a", "end-a"],
    )
