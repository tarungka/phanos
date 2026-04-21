"""LiveKit Agents worker — bridges audio to ``Chat.send`` via an SSE call.

This module is meant to run as its own process:

    python -m phanos.voice.agent dev      # development worker
    python -m phanos.voice.agent start    # production worker

It is intentionally the **only** part of the codebase that imports
``livekit.*`` — the rest of Phanos has no LiveKit dependency.

Pipeline:
1. Silero VAD detects speech turns.
2. Local Whisper-compatible STT transcribes (faster-whisper-server / Speaches
   exposing the OpenAI ``/v1/audio/transcriptions`` shape).
3. Custom ``llm_node`` POSTs the transcript to FastAPI's
   ``/internal/voice/turn`` endpoint and consumes the SSE stream, yielding
   each ``content`` event as a ``ChatChunk`` so the LiveKit pipeline feeds
   the words into TTS.
4. Local TTS (Kokoro-FastAPI exposing the OpenAI ``/v1/audio/speech`` shape)
   synthesises audio.

The dummy LLM passed to ``AgentSession`` is required by the constructor but
is never invoked — ``llm_node`` is the substitution point.

Configuration via env vars:

* ``PHANOS_API_BASE``        FastAPI base URL (default ``http://localhost:8000``)
* ``LIVEKIT_URL``            LiveKit server URL
* ``LIVEKIT_API_KEY``        LiveKit API key
* ``LIVEKIT_API_SECRET``     LiveKit API secret
* ``PHANOS_STT_BASE_URL``    OpenAI-compat STT (default ``http://localhost:8001/v1``)
* ``PHANOS_STT_MODEL``       STT model id (default ``Systran/faster-whisper-small``)
* ``PHANOS_TTS_BASE_URL``    OpenAI-compat TTS (default ``http://localhost:8880/v1``)
* ``PHANOS_TTS_MODEL``       TTS model id (default ``kokoro``)
* ``PHANOS_TTS_VOICE``       TTS voice (default ``af_bella``)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections.abc import AsyncIterable

logger = logging.getLogger("phanos.voice.agent")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


PHANOS_API_BASE = _env("PHANOS_API_BASE", "http://localhost:8000")
STT_BASE_URL = _env("PHANOS_STT_BASE_URL", "http://localhost:8001/v1")
STT_MODEL = _env("PHANOS_STT_MODEL", "Systran/faster-whisper-small")
TTS_BASE_URL = _env("PHANOS_TTS_BASE_URL", "http://localhost:8880/v1")
TTS_MODEL = _env("PHANOS_TTS_MODEL", "kokoro")
TTS_VOICE = _env("PHANOS_TTS_VOICE", "af_bella")


def _session_id_from_room(room_name: str) -> str | None:
    """Room names follow ``session-<id>`` per ``voice.token.room_for_session``."""
    if not room_name.startswith("session-"):
        return None
    return room_name.removeprefix("session-")


async def _stream_turn_from_phanos(
    session_id: str,
    transcript: str,
) -> AsyncIterable[dict]:
    """POST to ``/internal/voice/turn`` and yield decoded SSE event dicts."""
    import httpx

    url = f"{PHANOS_API_BASE.rstrip('/')}/internal/voice/turn"
    payload = {"session_id": session_id, "transcript": transcript}
    timeout = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=30.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        async with client.stream("POST", url, json=payload) as resp:
            resp.raise_for_status()
            buf = ""
            async for chunk in resp.aiter_text():
                buf += chunk
                while "\n\n" in buf:
                    raw, buf = buf.split("\n\n", 1)
                    for line in raw.splitlines():
                        if not line.startswith("data: "):
                            continue
                        try:
                            yield json.loads(line.removeprefix("data: "))
                        except json.JSONDecodeError:
                            logger.warning("voice.agent: bad SSE line %r", line[:200])


def _extract_latest_user_text(chat_ctx) -> str:
    """Pull the text of the most recent user message from a LiveKit ChatContext.

    LiveKit's ``ChatMessage.content`` shape varies by version: it may be a
    plain string, a list of strings (text-only), a list of dicts, or a list
    of typed parts with a ``.text`` attribute (text + image multimodal). We
    handle every shape rather than guessing the exact one.
    """
    items = getattr(chat_ctx, "items", None) or []
    for msg in reversed(items):
        if getattr(msg, "role", None) != "user":
            continue
        # Prefer a ready-made text accessor if the version provides one.
        for attr in ("text_content", "text"):
            v = getattr(msg, attr, None)
            if callable(v):
                try:
                    v = v()
                except Exception:
                    v = None
            if isinstance(v, str) and v.strip():
                return v
        content = getattr(msg, "content", None)
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts: list[str] = []
            for p in content:
                if isinstance(p, str):
                    parts.append(p)
                elif isinstance(p, dict):
                    if isinstance(p.get("text"), str):
                        parts.append(p["text"])
                else:
                    t = getattr(p, "text", None)
                    if isinstance(t, str):
                        parts.append(t)
            return " ".join(parts).strip()
        return ""
    return ""


def _build_agent_class():
    """Defer LiveKit imports so the rest of the project loads without them."""
    from livekit.agents import Agent, ChatContext
    from livekit.agents.llm import ChatChunk, ChoiceDelta

    class PhanosAgent(Agent):
        def __init__(self, session_id: str) -> None:
            super().__init__(
                instructions=(
                    "You are Phanos's voice mode. Keep replies short and "
                    "conversational since they will be spoken aloud."
                ),
            )
            self._session_id = session_id

        async def llm_node(  # type: ignore[override]
            self,
            chat_ctx: ChatContext,
            tools,
            model_settings,
        ):
            # Pull the most recent user message — that's what STT just produced.
            transcript = _extract_latest_user_text(chat_ctx)
            logger.info("voice.agent: turn transcript=%r", transcript[:200])

            if not transcript.strip():
                logger.warning(
                    "voice.agent: empty transcript, skipping turn (chat_ctx items=%d)",
                    len(getattr(chat_ctx, "items", []) or []),
                )
                return

            chunk_id = uuid.uuid4().hex
            try:
                async for ev in _stream_turn_from_phanos(self._session_id, transcript):
                    name = ev.get("event")
                    if name == "content":
                        yield ChatChunk(
                            id=chunk_id,
                            delta=ChoiceDelta(role="assistant", content=ev.get("content", "")),
                        )
                    elif name == "done":
                        return
                    elif name == "cancelled":
                        # Surface a brief spoken acknowledgement of barge-in.
                        return
                    # Other events (tool_call, subagent_*, thinking, usage) are
                    # rendered by the text WS subscriber — voice ignores them.
            except Exception:
                logger.exception("voice.agent: turn stream failed")
                yield ChatChunk(
                    id=chunk_id,
                    delta=ChoiceDelta(
                        role="assistant",
                        content="Sorry, I lost the connection to the chat backend.",
                    ),
                )

    return PhanosAgent


def _build_kokoro_tts():
    """Custom TTS subclass that talks to Kokoro-FastAPI's plain /v1/audio/speech.

    The vendored ``livekit-plugins-openai`` TTS uses ``stream_format="sse"`` —
    OpenAI's newer ``speech.audio.delta`` SSE protocol — which Kokoro doesn't
    implement. Kokoro returns raw PCM bytes in one chunked response, so we
    read it and push frames into the LiveKit emitter directly.
    """
    import httpx
    from livekit.agents import APIConnectOptions, tts

    KOKORO_SAMPLE_RATE = 24000
    KOKORO_NUM_CHANNELS = 1

    class _KokoroChunkedStream(tts.ChunkedStream):
        async def _run(self, output_emitter) -> None:  # type: ignore[override]
            output_emitter.initialize(
                request_id=uuid.uuid4().hex,
                sample_rate=KOKORO_SAMPLE_RATE,
                num_channels=KOKORO_NUM_CHANNELS,
                mime_type="audio/pcm",
            )
            payload = {
                "model": TTS_MODEL,
                "input": self._input_text,
                "voice": TTS_VOICE,
                "response_format": "pcm",
            }
            url = f"{TTS_BASE_URL.rstrip('/')}/audio/speech"
            timeout = httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=30.0)
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream("POST", url, json=payload) as resp:
                    resp.raise_for_status()
                    async for chunk in resp.aiter_bytes():
                        if chunk:
                            output_emitter.push(chunk)
            output_emitter.flush()

    class KokoroTTS(tts.TTS):
        def __init__(self) -> None:
            super().__init__(
                capabilities=tts.TTSCapabilities(streaming=False),
                sample_rate=KOKORO_SAMPLE_RATE,
                num_channels=KOKORO_NUM_CHANNELS,
            )

        def synthesize(  # type: ignore[override]
            self,
            text: str,
            *,
            conn_options: APIConnectOptions = None,  # type: ignore[assignment]
        ) -> "_KokoroChunkedStream":
            from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS
            return _KokoroChunkedStream(
                tts=self,
                input_text=text,
                conn_options=conn_options or DEFAULT_API_CONNECT_OPTIONS,
            )

    return KokoroTTS


def _build_session(session_id: str):
    """Construct an AgentSession wired to the local stack."""
    from livekit.agents import AgentSession
    from livekit.plugins import openai, silero

    PhanosAgent = _build_agent_class()
    KokoroTTS = _build_kokoro_tts()

    stt = openai.STT(
        base_url=STT_BASE_URL,
        model=STT_MODEL,
        api_key="not-needed",
    )
    # Dummy LLM — never invoked because PhanosAgent.llm_node short-circuits.
    dummy_llm = openai.LLM(
        model="phanos-bridge",
        base_url="http://invalid.local/v1",
        api_key="not-needed",
    )

    session = AgentSession(
        vad=silero.VAD.load(),
        stt=stt,
        llm=dummy_llm,
        tts=KokoroTTS(),
    )
    return session, PhanosAgent(session_id)


async def entrypoint(ctx) -> None:  # ctx: JobContext
    """Worker entrypoint dispatched per LiveKit room."""
    await ctx.connect()
    room_name = ctx.room.name
    session_id = _session_id_from_room(room_name)
    if not session_id:
        logger.error("voice.agent: room name %r does not match session-<id>", room_name)
        return

    logger.info("voice.agent: joining room=%s session=%s", room_name, session_id)
    session, agent = _build_session(session_id)
    await session.start(room=ctx.room, agent=agent)


def main() -> None:
    """CLI entry: ``python -m phanos.voice.agent dev``.

    Pulls LiveKit URL/key/secret from env via ``LiveKitConfig.from_env`` so
    the worker uses the same dev defaults the token endpoint mints against —
    no need to export env vars when running the docker-compose stack as-is.
    """
    from livekit import agents

    from phanos.voice.token import LiveKitConfig

    cfg = LiveKitConfig.from_env()
    agents.cli.run_app(
        agents.WorkerOptions(
            entrypoint_fnc=entrypoint,
            ws_url=cfg.url,
            api_key=cfg.api_key,
            api_secret=cfg.api_secret,
        )
    )


if __name__ == "__main__":
    main()
