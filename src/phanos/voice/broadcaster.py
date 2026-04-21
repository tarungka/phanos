"""Fan-out for a single in-flight ``Chat.send`` generator.

One ``TurnBroadcaster`` per session owns the running turn. Subscribers attach
via ``subscribe()`` and receive every event yielded by the generator while
they are subscribed. Late subscribers see only the events that arrive after
they joined — there is no replay buffer.

Concurrency: ``run_turn`` assumes one turn at a time per broadcaster. The
caller is responsible for serialising turns by holding ``ChatHandle.turn_lock``
before invoking ``run_turn``.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any

logger = logging.getLogger("phanos.voice.broadcaster")


# Sentinel events placed on every subscriber queue to mark turn boundaries.
class _EndOfTurn:
    __slots__ = ()

    def __repr__(self) -> str:
        return "END_OF_TURN"


class _Cancelled:
    __slots__ = ()

    def __repr__(self) -> str:
        return "CANCELLED"


END_OF_TURN: Any = _EndOfTurn()
CANCELLED: Any = _Cancelled()


class TurnBroadcaster:
    """Fan-out for one in-flight Chat.send generator at a time."""

    def __init__(self, queue_maxsize: int = 256) -> None:
        self._subscribers: set[asyncio.Queue] = set()
        self._lock = asyncio.Lock()
        self._queue_maxsize = queue_maxsize
        self._current_task: asyncio.Task | None = None

    @property
    def current_task(self) -> asyncio.Task | None:
        return self._current_task

    @property
    def is_running(self) -> bool:
        return self._current_task is not None and not self._current_task.done()

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue]:
        """Yield a bounded queue receiving every event during the subscription.

        ``END_OF_TURN`` and ``CANCELLED`` are pushed to mark turn boundaries —
        subscribers stay attached across multiple turns and reset their per-turn
        state on these sentinels.
        """
        q: asyncio.Queue = asyncio.Queue(maxsize=self._queue_maxsize)
        async with self._lock:
            self._subscribers.add(q)
        try:
            yield q
        finally:
            async with self._lock:
                self._subscribers.discard(q)

    async def _fanout(self, event: Any) -> None:
        # Snapshot — subscribers can come and go while we iterate.
        for q in list(self._subscribers):
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # Drop oldest, push new. We accept losing intermediate
                # screenshot/log events under back-pressure but want the most
                # recent state delivered.
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    q.put_nowait(event)
                except asyncio.QueueFull:
                    logger.warning("broadcaster: subscriber queue saturated, dropping event")

    async def run_turn(
        self,
        gen_factory: Callable[[], AsyncIterator[Any]],
        on_complete: Callable[[bool], Awaitable[None]] | None = None,
    ) -> asyncio.Task:
        """Start iterating the generator returned by ``gen_factory`` and fan
        every event to current subscribers.

        ``on_complete(cancelled: bool)`` is awaited after the turn finishes.
        Returns the task so callers can ``cancel()`` it for barge-in.
        """
        if self.is_running:
            raise RuntimeError("turn already in progress")

        async def _run() -> None:
            cancelled = False
            try:
                async for event in gen_factory():
                    await self._fanout(event)
            except asyncio.CancelledError:
                cancelled = True
                logger.info("broadcaster: turn cancelled")
                await self._fanout(CANCELLED)
                raise
            except Exception:
                logger.exception("broadcaster: turn raised")
                await self._fanout(CANCELLED)
                raise
            else:
                await self._fanout(END_OF_TURN)
            finally:
                if on_complete is not None:
                    try:
                        await on_complete(cancelled)
                    except Exception:
                        logger.exception("broadcaster: on_complete raised")

        self._current_task = asyncio.create_task(_run())
        return self._current_task

    async def cancel_current(self) -> None:
        """Cancel the in-flight turn, if any. Awaits its completion."""
        task = self._current_task
        if task is None or task.done():
            return
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
