"""Tests for ``phanos.voice.broadcaster``."""

from __future__ import annotations

import asyncio

import pytest

from phanos.voice.broadcaster import CANCELLED, END_OF_TURN, TurnBroadcaster


async def _gen(items, delay=0.0):
    for it in items:
        if delay:
            await asyncio.sleep(delay)
        yield it


async def _drain_until(q: asyncio.Queue, sentinel) -> list:
    out: list = []
    while True:
        ev = await q.get()
        if ev is sentinel:
            return out
        out.append(ev)


async def test_single_subscriber_receives_events_and_end_sentinel() -> None:
    b = TurnBroadcaster()
    async with b.subscribe() as q:
        await b.run_turn(lambda: _gen(["a", "b", "c"]))
        events = await _drain_until(q, END_OF_TURN)
        assert events == ["a", "b", "c"]
        await b.current_task


async def test_two_subscribers_both_receive_all_events() -> None:
    b = TurnBroadcaster()
    async with b.subscribe() as q1, b.subscribe() as q2:
        await b.run_turn(lambda: _gen(["x", "y"]))
        ev1 = await _drain_until(q1, END_OF_TURN)
        ev2 = await _drain_until(q2, END_OF_TURN)
        assert ev1 == ev2 == ["x", "y"]


async def test_cancellation_pushes_cancelled_sentinel() -> None:
    b = TurnBroadcaster()

    async def _slow():
        for i in range(100):
            await asyncio.sleep(0.05)
            yield i

    async with b.subscribe() as q:
        task = await b.run_turn(_slow)
        await asyncio.sleep(0.06)  # let one item through
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # The sentinel must be observable on the queue
        seen_cancel = False
        while not q.empty() or not seen_cancel:
            ev = await asyncio.wait_for(q.get(), timeout=1.0)
            if ev is CANCELLED:
                seen_cancel = True
                break
        assert seen_cancel


async def test_kill_one_subscriber_other_keeps_receiving() -> None:
    b = TurnBroadcaster()

    async def _slow():
        for i in range(5):
            await asyncio.sleep(0.02)
            yield i

    received_b: list = []

    async def consume_b(q):
        while True:
            ev = await q.get()
            if ev is END_OF_TURN:
                return
            received_b.append(ev)

    async with b.subscribe() as q_b:
        consumer_b = asyncio.create_task(consume_b(q_b))

        async with b.subscribe() as q_a:
            await b.run_turn(_slow)
            # Read one event then exit the subscription early
            _ = await q_a.get()

        # B must still receive the remaining events
        await consumer_b
        assert received_b == [0, 1, 2, 3, 4]
        await b.current_task


async def test_on_complete_called_with_cancelled_flag() -> None:
    b = TurnBroadcaster()
    seen: list[bool] = []

    async def on_complete(cancelled: bool) -> None:
        seen.append(cancelled)

    async with b.subscribe() as q:
        await b.run_turn(lambda: _gen(["a"]), on_complete=on_complete)
        await _drain_until(q, END_OF_TURN)
        await b.current_task
    assert seen == [False]

    # Now cancellation
    async def _slow():
        for i in range(100):
            await asyncio.sleep(0.05)
            yield i

    async with b.subscribe() as q:
        await b.run_turn(_slow, on_complete=on_complete)
        await asyncio.sleep(0.06)
        await b.cancel_current()
    assert seen == [False, True]


async def test_run_turn_rejected_when_already_running() -> None:
    b = TurnBroadcaster()

    async def _slow():
        for i in range(10):
            await asyncio.sleep(0.05)
            yield i

    await b.run_turn(_slow)
    with pytest.raises(RuntimeError, match="already in progress"):
        await b.run_turn(_slow)
    await b.cancel_current()
