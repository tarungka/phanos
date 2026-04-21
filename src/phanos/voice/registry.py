"""Process-wide registry of ``ChatHandle`` keyed by session id.

The same ``ChatHandle`` is resolved by both the ``/ws/chat`` WebSocket handler
and the LiveKit voice agent's internal SSE bridge, so a single ``Chat`` (and
its message history) is shared across text and voice for a given session.

Eviction: idle handles are dropped after ``idle_ttl_seconds`` of inactivity.
The on-disk session JSON is always the source of truth — handles re-hydrate
from disk on miss.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from phanos import sessions
from phanos.chat import Chat
from phanos.voice.broadcaster import TurnBroadcaster

logger = logging.getLogger("phanos.voice.registry")


@dataclass
class ChatHandle:
    """Per-session shared state.

    ``turn_lock`` serialises ``Chat.send`` calls (Chat mutates ``_messages``
    and is non-reentrant). ``broadcaster`` fans the running turn's events to
    all current subscribers (text WS, voice agent).
    """

    session_id: str
    chat: Chat
    turn_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    broadcaster: TurnBroadcaster = field(default_factory=TurnBroadcaster)
    last_used: float = field(default_factory=time.time)


class SessionRegistry:
    """Process-wide ``dict[session_id, ChatHandle]`` with TTL eviction."""

    def __init__(self, idle_ttl_seconds: float = 1800.0) -> None:
        self._handles: dict[str, ChatHandle] = {}
        self._lock = asyncio.Lock()
        self._idle_ttl = idle_ttl_seconds
        self._evictor_task: asyncio.Task | None = None

    async def get_or_create(
        self,
        session_id: str,
        load_from_disk: bool = True,
    ) -> ChatHandle:
        """Return the handle, creating + rehydrating from disk on miss."""
        async with self._lock:
            handle = self._handles.get(session_id)
            if handle is None:
                chat = Chat()
                if load_from_disk:
                    session = sessions.load_session(session_id)
                    if session is not None and session.messages:
                        chat._messages = list(session.messages)
                        logger.info(
                            "registry: created handle id=%s n_messages=%d (from disk)",
                            session_id, len(session.messages),
                        )
                    else:
                        logger.info("registry: created handle id=%s (fresh)", session_id)
                handle = ChatHandle(session_id=session_id, chat=chat)
                self._handles[session_id] = handle
            handle.last_used = time.time()
            return handle

    async def register(self, session_id: str, chat: Chat) -> ChatHandle:
        """Attach an existing ``Chat`` instance under ``session_id``.

        Used when the caller already constructed/loaded a Chat itself and
        wants subsequent lookups to share it.
        """
        async with self._lock:
            handle = self._handles.get(session_id)
            if handle is None:
                handle = ChatHandle(session_id=session_id, chat=chat)
                self._handles[session_id] = handle
            else:
                handle.chat = chat
            handle.last_used = time.time()
            return handle

    def get(self, session_id: str) -> ChatHandle | None:
        return self._handles.get(session_id)

    async def evict(self, session_id: str) -> None:
        async with self._lock:
            handle = self._handles.pop(session_id, None)
        if handle is not None:
            await handle.broadcaster.cancel_current()
            logger.info("registry: evicted id=%s", session_id)

    async def evict_all(self) -> None:
        async with self._lock:
            ids = list(self._handles.keys())
        for sid in ids:
            await self.evict(sid)

    async def start_evictor(self) -> None:
        if self._evictor_task is not None:
            return
        self._evictor_task = asyncio.create_task(self._evict_loop())

    async def stop_evictor(self) -> None:
        if self._evictor_task is None:
            return
        self._evictor_task.cancel()
        try:
            await self._evictor_task
        except asyncio.CancelledError:
            pass
        self._evictor_task = None

    async def _evict_loop(self) -> None:
        while True:
            try:
                await asyncio.sleep(60.0)
                cutoff = time.time() - self._idle_ttl
                async with self._lock:
                    stale = [
                        sid for sid, h in self._handles.items()
                        if h.last_used < cutoff and not h.broadcaster.is_running
                    ]
                for sid in stale:
                    await self.evict(sid)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("registry: evictor loop error")


def repair_after_cancel(messages: list[dict]) -> bool:
    """Append a placeholder ``[interrupted]`` assistant turn if the last
    message is an unanswered user turn.

    Why: ``Chat.send`` appends the user message before streaming any tokens.
    If a turn is cancelled (barge-in or WS 'stop') before the assistant
    finishes, the conversation history ends with a dangling user turn and
    the next prompt sees two consecutive user messages, which most providers
    reject. Returns True if a repair was applied.
    """
    if not messages:
        return False
    last = messages[-1]
    if last.get("role") != "user":
        return False
    messages.append({"role": "assistant", "content": "[interrupted]"})
    return True


_registry: SessionRegistry | None = None


def get_registry() -> SessionRegistry:
    """Process-wide singleton. The FastAPI app and the voice SSE bridge both
    use this same instance. The LiveKit agent worker is a separate process —
    it accesses sessions through the SSE endpoint rather than this registry
    directly.
    """
    global _registry
    if _registry is None:
        _registry = SessionRegistry()
    return _registry
