"""FastAPI web server for Phanos chatbot."""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

import httpx

# Configure logging FIRST so every other import picks up the handlers.
from phanos.logging_setup import setup_logging, summarize
setup_logging()
logger = logging.getLogger("phanos.web")

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from phanos.chat import (
    ApprovalRequest, Chat, ContentChunk, StreamDone, SubAgentDone,
    SubAgentScreenshot, SubAgentStart, SubAgentThinking, SubAgentToolCall,
    ThinkingChunk, ToolCall, UsageInfo,
)
from phanos.mcp_bridge import MCPBridge
from phanos import sessions
from phanos.settings import get_settings, save_settings, set_global
from phanos.browser_agent import PersistentBrowser, BrowserBusyError, BrowserStep, BrowserLog, BrowserDone
from phanos.voice.broadcaster import CANCELLED, END_OF_TURN
from phanos.voice.registry import ChatHandle, get_registry, repair_after_cancel
from phanos.voice.token import LiveKitConfig, mint_user_token, room_for_session

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent.parent / "frontend" / "dist"
LEGACY_STATIC = Path(__file__).parent / "static"

bridge = MCPBridge()


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    await bridge.connect(enabled=set(s.mcp.enabled))
    registry = get_registry()
    await registry.start_evictor()
    yield
    await registry.stop_evictor()
    await registry.evict_all()
    await bridge.disconnect()


app = FastAPI(title="Phanos", lifespan=lifespan)


# --- Settings helpers ---

def _mask_key(key: str) -> dict:
    if not key:
        return {"set": False, "preview": ""}
    tail = key[-4:] if len(key) >= 4 else "••••"
    return {"set": True, "preview": f"{key[:3]}•••••{tail}"}


# --- REST API for settings ---

@app.get("/api/settings")
async def api_get_settings():
    s = get_settings()
    body = s.to_dict()
    body["api_keys"] = {
        "openai": _mask_key(s.api_keys.openai),
        "anthropic": _mask_key(s.api_keys.anthropic),
        "gemini": _mask_key(s.api_keys.gemini),
        "ollama_url": s.api_keys.ollama_url,
    }
    return body


@app.post("/api/settings")
async def api_post_settings(patch: dict):
    s = get_settings()
    # Handle api_keys specially: accept raw strings, ignore masked dict shapes
    if isinstance(patch.get("api_keys"), dict):
        target = s.api_keys
        for k, v in patch["api_keys"].items():
            if k == "ollama_url" and isinstance(v, str):
                target.ollama_url = v
            elif k in ("openai", "anthropic", "gemini") and isinstance(v, str):
                setattr(target, k, v)  # empty string clears the key
    for section in ("chat", "agent", "browser", "mcp"):
        data = patch.get(section)
        if not isinstance(data, dict):
            continue
        target = getattr(s, section)
        for k, v in data.items():
            if hasattr(target, k):
                setattr(target, k, v)
    if "active_preset" in patch:
        s.active_preset = patch["active_preset"]
    save_settings(s)
    s.notify()
    # Hot-reconnect is attempted; if anyio cancel-scope constraints prevent it
    # (e.g. the stdio_client contexts were created in the lifespan task), we log
    # a warning and skip — the user must restart the server for MCP changes.
    if "mcp" in patch:
        try:
            await bridge.reconnect(set(s.mcp.enabled))
            logger.info("MCP bridge reconnected with enabled=%s", s.mcp.enabled)
        except Exception:
            logger.warning(
                "MCP hot-reconnect failed (anyio cancel-scope limitation) — "
                "restart the server for MCP changes to take effect"
            )
    return await api_get_settings()


@app.get("/api/mcp/servers")
async def api_mcp_servers():
    config_path = Path("mcp_servers.json")
    if not config_path.exists():
        return {"servers": []}
    try:
        raw = json.loads(config_path.read_text())
    except Exception:
        return {"servers": []}
    all_names = list(raw.get("mcpServers", {}).keys())
    s = get_settings()
    return {
        "servers": [
            {"name": n, "enabled": n in s.mcp.enabled}
            for n in all_names
        ]
    }


@app.get("/api/models/ollama")
async def api_ollama_models():
    s = get_settings()
    base = s.api_keys.ollama_url.rstrip("/").removesuffix("/v1")
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(f"{base}/api/tags")
            r.raise_for_status()
            data = r.json()
            return {"models": [m["name"] for m in data.get("models", [])], "error": None}
    except Exception as e:
        return {"models": [], "error": str(e)}


@app.post("/api/settings/test-connection")
async def api_test_connection(body: dict):
    provider = body.get("provider")
    s = get_settings()
    try:
        if provider == "ollama":
            async with httpx.AsyncClient(timeout=3.0) as c:
                r = await c.get(s.api_keys.ollama_url.rstrip("/").removesuffix("/v1") + "/api/tags")
                r.raise_for_status()
        elif provider == "openai":
            from openai import AsyncOpenAI
            client = AsyncOpenAI(api_key=s.api_keys.openai)
            await client.models.list()
        elif provider == "anthropic":
            from anthropic import AsyncAnthropic
            client = AsyncAnthropic(api_key=s.api_keys.anthropic)
            await client.models.list()
        elif provider == "gemini":
            from google import genai
            client = genai.Client(api_key=s.api_keys.gemini)
            await client.aio.models.list()
        else:
            return {"ok": False, "error": f"Unknown provider: {provider}"}
        return {"ok": True, "error": None}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# --- REST API for sessions ---

@app.get("/api/sessions")
async def api_list_sessions():
    return [asdict(s) for s in sessions.list_sessions()]


@app.post("/api/sessions")
async def api_create_session(body: dict | None = None):
    title = (body or {}).get("title", "New conversation")
    session = sessions.create_session(title)
    return asdict(session.meta)


@app.get("/api/sessions/{session_id}")
async def api_get_session(session_id: str):
    session = sessions.load_session(session_id)
    if not session:
        return {"error": "not found"}
    return {"meta": asdict(session.meta), "messages": session.messages}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str):
    deleted = sessions.delete_session(session_id)
    return {"deleted": deleted}


@app.patch("/api/sessions/{session_id}")
async def api_update_session(session_id: str, body: dict):
    if "title" in body:
        sessions.rename_session(session_id, body["title"])
    return {"ok": True}


@app.get("/api/screenshots/{filename}")
async def api_screenshot(filename: str):
    from fastapi.responses import FileResponse
    from phanos.paths import SCREENSHOTS_DIR
    filepath = SCREENSHOTS_DIR / filename
    if filepath.exists():
        return FileResponse(filepath, media_type="image/jpeg")
    return {"error": "not found"}


@app.get("/api/sessions/{session_id}/log")
async def api_session_log(session_id: str):
    """Human-readable log of a chat session for debugging."""
    from fastapi.responses import PlainTextResponse
    session = sessions.load_session(session_id)
    if not session:
        return PlainTextResponse(f"Session {session_id} not found", status_code=404)

    lines = []
    lines.append(f"=== Session: {session.meta.title} ===")
    lines.append(f"ID: {session.meta.id}")
    lines.append(f"Messages: {session.meta.message_count}")
    lines.append(f"Created: {session.meta.created_at}")
    lines.append(f"Updated: {session.meta.updated_at}")
    lines.append("=" * 60)
    lines.append("")

    for i, m in enumerate(session.messages):
        role = m.get("role", "?").upper()
        content = m.get("content")

        # Format multimodal content
        if isinstance(content, list):
            text_parts = [p.get("text", "") for p in content if p.get("type") == "text"]
            has_image = any(p.get("type") == "image_url" for p in content)
            content = " ".join(text_parts)
            if has_image:
                content += " [+image]"

        # Tool calls
        tool_calls = m.get("tool_calls")
        if tool_calls:
            lines.append(f"[{i}] {role}:")
            if content:
                lines.append(f"  Content: {content}")
            for tc in tool_calls:
                fn = tc.get("function", {})
                name = fn.get("name", "?")
                args = fn.get("arguments", "")
                # Parse args for readability
                try:
                    parsed = json.loads(args) if isinstance(args, str) else args
                    args_str = json.dumps(parsed, indent=4)
                except Exception:
                    args_str = str(args)
                lines.append(f"  -> TOOL CALL: {name}()")
                lines.append(f"     Args: {args_str}")
            lines.append("")
            continue

        # Tool results
        tool_call_id = m.get("tool_call_id")
        if tool_call_id:
            truncated = (content or "")[:500]
            lines.append(f"[{i}] TOOL RESULT (id={tool_call_id}):")
            lines.append(f"  {truncated}")
            lines.append("")
            continue

        # Regular message
        truncated = (content or "")[:1000]
        lines.append(f"[{i}] {role}:")
        lines.append(f"  {truncated}")
        lines.append("")

    return PlainTextResponse("\n".join(lines))



# --- WebSocket chat ---

@app.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    await ws.accept()
    ws_id = uuid.uuid4().hex[:8]
    logger.info("ws_chat: connected id=%s peer=%s", ws_id, getattr(ws.client, "host", "?"))

    registry = get_registry()
    handle: ChatHandle | None = None
    current_session: sessions.SessionData | None = None
    pump_task: asyncio.Task | None = None

    incoming: asyncio.Queue[dict | None] = asyncio.Queue()

    # Per-session persistent browsers, kept alive across chat-to-chat navigation
    # within the SPA; torn down in the WS finally block on tab close.
    browsers: dict[str, PersistentBrowser] = {}
    current_session_id: dict[str, str | None] = {"id": None}
    frame_forwarders: dict[str, asyncio.Task] = {}

    approval_event = asyncio.Event()
    approval_result: dict = {"approved": False}

    async def _forward_frames(pb: PersistentBrowser):
        while True:
            frame = await pb.frame_queue.get()
            if frame is None:
                break
            if current_session_id["id"] != pb.session_id:
                continue
            try:
                await ws.send_text(json.dumps({
                    "type": "browser_panel_frame",
                    "data": frame.data,
                    "timestamp": frame.timestamp,
                }))
            except Exception:
                break

    async def _ensure_browser(session_id: str) -> PersistentBrowser:
        pb = browsers.get(session_id)
        if pb is None:
            logger.info("ws=%s ensure_browser: creating PersistentBrowser session=%s", ws_id, session_id)
            pb = await PersistentBrowser.create(session_id)
            browsers[session_id] = pb
            frame_forwarders[session_id] = asyncio.create_task(_forward_frames(pb))
        await ws.send_text(json.dumps({
            "type": "browser_panel_open",
            "session_id": session_id,
            "last_frame": pb._last_frame.data if pb._last_frame else None,
        }))
        return pb

    async def approve_tool(req: ApprovalRequest) -> bool:
        approval_event.clear()
        await ws.send_text(json.dumps({
            "type": "approval_request",
            "tool_call_id": req.tool_call_id,
            "name": req.name,
            "arguments": req.arguments,
        }))
        await approval_event.wait()
        return approval_result["approved"]

    async def _render_event(item, h: ChatHandle) -> None:
        """Render a single Chat.send event to the WS client."""
        if isinstance(item, ThinkingChunk):
            await ws.send_text(json.dumps({"type": "thinking", "content": item.content}))
        elif isinstance(item, ContentChunk):
            await ws.send_text(json.dumps({"type": "token", "content": item.content}))
        elif isinstance(item, SubAgentStart):
            await ws.send_text(json.dumps({
                "type": "subagent_start", "task": item.task, "tools": item.tools,
            }))
        elif isinstance(item, SubAgentThinking):
            await ws.send_text(json.dumps({"type": "subagent_thinking", "content": item.content}))
        elif isinstance(item, SubAgentToolCall):
            await ws.send_text(json.dumps({
                "type": "subagent_tool_call", "name": item.name,
                "arguments": item.arguments, "result": item.result[:2000],
            }))
        elif isinstance(item, SubAgentScreenshot):
            await ws.send_text(json.dumps({
                "type": "subagent_screenshot", "image": item.image,
                "action": item.action, "thinking": item.thinking,
                "step": item.step, "url": item.url, "duration": item.duration,
            }))
        elif isinstance(item, SubAgentDone):
            await ws.send_text(json.dumps({"type": "subagent_done", "result": item.result[:2000]}))
        elif isinstance(item, ApprovalRequest):
            pass  # already pushed by approve_tool callback
        elif isinstance(item, ToolCall):
            if item.name == "delegate_browser":
                task_desc = item.arguments.get("task", "")
                browser_tool_call_id = item.id

                async def run_browser_bg(task: str, tool_call_id: str, session_id: str):
                    steps_captured: list[dict] = []
                    try:
                        pb = await _ensure_browser(session_id)
                        await ws.send_text(json.dumps({"type": "browser_panel_busy", "busy": True}))
                        final_result = ""
                        async for progress in pb.run_agent(task):
                            if isinstance(progress, BrowserStep):
                                steps_captured.append({
                                    "image": progress.screenshot,
                                    "action": progress.action,
                                    "thinking": progress.thinking,
                                    "step": progress.step,
                                    "url": progress.url,
                                    "duration": progress.duration,
                                })
                                await ws.send_text(json.dumps({
                                    "type": "browser_panel_step",
                                    "image": progress.screenshot,
                                    "action": progress.action,
                                    "thinking": progress.thinking,
                                    "step": progress.step,
                                    "url": progress.url,
                                    "duration": progress.duration,
                                }))
                            elif isinstance(progress, BrowserLog):
                                await ws.send_text(json.dumps({
                                    "type": "browser_panel_log",
                                    "message": progress.message,
                                    "level": progress.level,
                                }))
                            elif isinstance(progress, BrowserDone):
                                final_result = progress.result

                        stripped = final_result.lstrip()
                        is_await = stripped.startswith("[AWAIT_USER]")
                        is_bad = stripped.startswith("[BAD_TASK]")

                        if is_await:
                            tool_content = (
                                f"[Browser paused — waiting for user to complete a human-only step: "
                                f"{stripped.removeprefix('[AWAIT_USER]').strip()}]"
                            )
                        elif is_bad:
                            reason = stripped.removeprefix("[BAD_TASK]").strip()
                            tool_content = (
                                f"[Browser refused the task as malformed: {reason} "
                                f"Retry with a clear natural-language task that includes "
                                f"a URL or explicit action.]"
                            )
                            logger.warning(
                                "ws=%s run_browser_bg: BAD_TASK refusal — task=%r reason=%r",
                                ws_id, task[:200], reason,
                            )
                        else:
                            tool_content = f"[Browser result]: {final_result}"

                        for m in h.chat.messages:
                            if m.get("role") == "tool" and m.get("tool_call_id") == tool_call_id:
                                m["content"] = tool_content
                                break

                        await ws.send_text(json.dumps({"type": "browser_panel_busy", "busy": False}))

                        if is_await:
                            await ws.send_text(json.dumps({
                                "type": "browser_panel_await",
                                "reason": stripped.removeprefix("[AWAIT_USER]").strip(),
                                "original_task": task,
                            }))
                        else:
                            await ws.send_text(json.dumps({
                                "type": "browser_panel_done",
                                "result": (tool_content if is_bad else final_result)[:2000],
                                "steps": steps_captured,
                            }))

                        if current_session:
                            current_session.messages = list(h.chat.messages)
                            sessions.save_session(current_session)
                    except BrowserBusyError as e:
                        await ws.send_text(json.dumps({"type": "error", "content": str(e)}))
                    except Exception as e:
                        logger.exception("Background browser agent error")
                        await ws.send_text(json.dumps({
                            "type": "error",
                            "content": f"Browser agent error: {e}",
                        }))

                browser_session_id = (
                    current_session.meta.id if current_session
                    else f"transient-{uuid.uuid4().hex[:8]}"
                )
                asyncio.create_task(run_browser_bg(task_desc, browser_tool_call_id, browser_session_id))
                await ws.send_text(json.dumps({
                    "type": "tool_call",
                    "name": "delegate",
                    "arguments": item.arguments,
                    "result": "Browser session started — you can continue chatting",
                }))
            else:
                await ws.send_text(json.dumps({
                    "type": "tool_call",
                    "name": item.name,
                    "arguments": item.arguments,
                    "result": item.result[:2000],
                }))
        elif isinstance(item, StreamDone):
            # Suppressed — the broadcaster's END_OF_TURN sentinel triggers the
            # WS 'done' message exactly once per turn.
            pass
        elif isinstance(item, UsageInfo):
            await ws.send_text(json.dumps({
                "type": "usage",
                "prompt_tokens": item.prompt_tokens,
                "completion_tokens": item.completion_tokens,
                "total_tokens": item.total_tokens,
                "context_window": item.context_window,
            }))
            if h.chat.needs_compaction(item.prompt_tokens):
                try:
                    summary, saved = await h.chat.compact()
                    if saved > 0:
                        await ws.send_text(json.dumps({
                            "type": "compacted",
                            "summary": summary[:500],
                            "tokens_saved": saved,
                        }))
                except Exception:
                    pass

    async def _pump_visual_events(h: ChatHandle):
        """Long-lived: subscribe to the broadcaster and render every event to WS.

        Stays subscribed across many turns. Voice-initiated turns (via the
        SSE bridge) appear here too, so the visual UI stays in sync regardless
        of which side started the turn.
        """
        async with h.broadcaster.subscribe() as q:
            while True:
                event = await q.get()
                if event is END_OF_TURN:
                    await ws.send_text(json.dumps({"type": "done"}))
                    continue
                if event is CANCELLED:
                    await ws.send_text(json.dumps({
                        "type": "info",
                        "content": "Generation stopped.",
                    }))
                    await ws.send_text(json.dumps({"type": "done"}))
                    continue
                try:
                    await _render_event(event, h)
                except Exception:
                    logger.exception("ws=%s render error", ws_id)

    async def _switch_handle(new_handle: ChatHandle | None) -> None:
        nonlocal handle, pump_task
        if pump_task is not None:
            pump_task.cancel()
            try:
                await pump_task
            except (asyncio.CancelledError, Exception):
                pass
            pump_task = None
        handle = new_handle
        if handle is not None:
            pump_task = asyncio.create_task(_pump_visual_events(handle))

    async def ws_receiver():
        try:
            while True:
                data = await ws.receive_text()
                try:
                    msg = json.loads(data)
                except Exception as e:
                    logger.warning("ws=%s recv: invalid JSON (%s): %r", ws_id, e, data[:200])
                    continue
                msg_type = msg.get("type", "")
                loggable = {k: (f"<{len(v)} bytes>" if isinstance(v, str) and len(v) > 200 else v)
                            for k, v in msg.items() if k not in ("image", "data", "last_frame")}
                logger.debug("ws=%s recv: type=%s payload=%s", ws_id, msg_type or "<no-type>", summarize(loggable, max_chars=400))

                if msg_type == "stop":
                    if handle is not None and handle.broadcaster.is_running:
                        logger.info("ws=%s recv stop: cancelling active stream", ws_id)
                        await handle.broadcaster.cancel_current()
                    continue

                if msg_type in ("browser_click", "browser_type", "browser_key", "browser_scroll", "browser_mouse_move"):
                    sid = current_session_id["id"]
                    pb = browsers.get(sid) if sid else None
                    stream = pb.stream if pb else None
                    if stream:
                        try:
                            if msg_type == "browser_click":
                                logger.info("Browser click: (%s, %s)", msg.get("x"), msg.get("y"))
                                await stream.click(msg.get("x", 0), msg.get("y", 0))
                            elif msg_type == "browser_type":
                                logger.info("Browser type: %s", msg.get("text", "")[:20])
                                await stream.type_text(msg.get("text", ""))
                            elif msg_type == "browser_key":
                                logger.info("Browser key: %s", msg.get("key"))
                                await stream.key_press(msg.get("key", ""))
                            elif msg_type == "browser_scroll":
                                await stream.scroll(msg.get("x", 0), msg.get("y", 0), delta_y=msg.get("deltaY", -120))
                            elif msg_type == "browser_mouse_move":
                                await stream.mouse_move(msg.get("x", 0), msg.get("y", 0))
                        except Exception as e:
                            logger.error("Browser input FAILED: %s", e)
                    else:
                        logger.warning("Browser input dropped — no active stream (type=%s)", msg_type)
                    continue

                if msg_type == "approval_response":
                    approval_result["approved"] = msg.get("approved", False)
                    approval_event.set()
                    continue

                await incoming.put(msg)
        except WebSocketDisconnect:
            await incoming.put(None)
        except Exception:
            await incoming.put(None)

    receiver_task = asyncio.create_task(ws_receiver())

    try:
        while True:
            msg = await incoming.get()
            if msg is None:
                break

            if msg.get("type") == "load_session":
                session_id = msg.get("session_id", "")
                logger.info("ws=%s load_session: id=%s", ws_id, session_id)
                session = sessions.load_session(session_id)
                if session:
                    current_session = session
                    current_session_id["id"] = session.meta.id
                    new_handle = await registry.get_or_create(session.meta.id, load_from_disk=False)
                    new_handle.chat._messages = list(session.messages)
                    await _switch_handle(new_handle)
                    logger.info(
                        "ws=%s load_session: loaded id=%s n_messages=%d title=%r",
                        ws_id, session.meta.id, len(session.messages), session.meta.title,
                    )
                    await ws.send_text(json.dumps({
                        "type": "session_loaded",
                        "session_id": session.meta.id,
                        "messages": session.messages,
                    }))
                    pb = browsers.get(session.meta.id)
                    if pb is not None:
                        await ws.send_text(json.dumps({
                            "type": "browser_panel_open",
                            "session_id": session.meta.id,
                            "last_frame": pb._last_frame.data if pb._last_frame else None,
                        }))
                    else:
                        await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                else:
                    logger.warning("ws=%s load_session: id=%s not found", ws_id, session_id)
                continue

            if msg.get("type") == "new_session":
                current_session = sessions.create_session(msg.get("title", "New conversation"))
                current_session_id["id"] = current_session.meta.id
                new_handle = await registry.register(current_session.meta.id, Chat())
                await _switch_handle(new_handle)
                logger.info("ws=%s new_session: id=%s", ws_id, current_session.meta.id)
                await ws.send_text(json.dumps({
                    "type": "session_created",
                    "session_id": current_session.meta.id,
                }))
                await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                continue

            if msg.get("type") == "browser_close":
                sid = current_session_id["id"]
                logger.info("ws=%s browser_close: session=%s has_browser=%s", ws_id, sid, sid in browsers if sid else False)
                if sid and sid in browsers:
                    task = frame_forwarders.pop(sid, None)
                    if task:
                        task.cancel()
                    try:
                        await browsers.pop(sid).close()
                    except Exception:
                        logger.exception("ws=%s browser_close: close() raised for session=%s", ws_id, sid)
                    await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                continue

            user_message = msg.get("message", "")
            if not user_message:
                continue

            user_image = msg.get("image")

            if handle is None:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "content": "No session loaded — create or load one before sending messages.",
                }))
                continue

            if user_message == "/clear":
                handle.chat.clear()
                if current_session:
                    current_session.messages = list(handle.chat.messages)
                    sessions.save_session(current_session)
                await ws.send_text(json.dumps({"type": "info", "content": "Conversation cleared."}))
                continue

            if user_message == "/tools":
                names = bridge.tool_names()
                await ws.send_text(json.dumps({"type": "tools", "content": names}))
                continue

            thinking_enabled = msg.get("thinking", False)
            active_handle = handle  # capture for the closures below

            async def _gen():
                async for ev in active_handle.chat.send(
                    user_message,
                    mcp_bridge=bridge,
                    thinking=thinking_enabled,
                    approve_tool=approve_tool,
                    image_url=user_image,
                ):
                    yield ev

            async def _on_complete(cancelled: bool) -> None:
                if cancelled:
                    repair_after_cancel(active_handle.chat.messages)
                if current_session:
                    current_session.messages = list(active_handle.chat.messages)
                    if current_session.meta.title == "New conversation" and user_message:
                        current_session.meta.title = user_message[:60]
                    sessions.save_session(current_session)

            try:
                async with active_handle.turn_lock:
                    await active_handle.broadcaster.run_turn(_gen, on_complete=_on_complete)
                    try:
                        await active_handle.broadcaster.current_task
                    except asyncio.CancelledError:
                        pass
            except Exception as e:
                logger.exception("Error processing message: %s", user_message[:100])
                await ws.send_text(json.dumps({"type": "error", "content": str(e)}))

    except (WebSocketDisconnect, Exception):
        if current_session and handle is not None:
            current_session.messages = list(handle.chat.messages)
            sessions.save_session(current_session)
    finally:
        if pump_task is not None:
            pump_task.cancel()
            try:
                await pump_task
            except (asyncio.CancelledError, Exception):
                pass
        logger.info("ws=%s cleanup: closing %d persistent browser(s)", ws_id, len(browsers))
        for sid, pb in list(browsers.items()):
            task = frame_forwarders.pop(sid, None)
            if task:
                task.cancel()
            try:
                await pb.close()
            except Exception:
                logger.exception("ws=%s cleanup: pb.close() raised for session=%s", ws_id, sid)
        browsers.clear()
        receiver_task.cancel()
        try:
            await receiver_task
        except (asyncio.CancelledError, Exception):
            pass
        logger.info("ws=%s disconnected", ws_id)


# --- Voice (LiveKit) ---

@app.post("/voice/token")
async def voice_token(body: dict):
    """Mint a LiveKit access token for the given session.

    Frontend payload: ``{"session_id": "...", "name": "..."}``.
    Response: ``{"url": "ws://...", "token": "<JWT>", "room": "session-..."}``.
    """
    session_id = body.get("session_id", "").strip()
    if not session_id:
        return {"error": "session_id required"}
    grant = mint_user_token(session_id, name=body.get("name"))
    return {
        "url": grant.url,
        "token": grant.token,
        "room": grant.room,
        "identity": grant.identity,
    }


@app.post("/internal/voice/turn")
async def voice_turn(body: dict):
    """Bridge endpoint called by the LiveKit agent worker.

    Body: ``{"session_id": "...", "transcript": "..."}``.

    The endpoint runs ``Chat.send(transcript)`` for the session via the shared
    broadcaster — which means the open ``/ws/chat`` (if any) sees the same
    events in real time. The response is a Server-Sent-Events stream of JSON
    objects, one per turn event, terminating with ``{"event": "done"}`` (or
    ``{"event": "cancelled"}``).

    Voice has no UI for write-tool approval, so the bridge auto-denies all
    approval requests. Users must switch to the text WebSocket to approve
    destructive operations.
    """
    from fastapi.responses import StreamingResponse

    session_id = body.get("session_id", "").strip()
    transcript = body.get("transcript", "").strip()
    if not session_id or not transcript:
        return {"error": "session_id and transcript required"}

    registry = get_registry()
    handle = await registry.get_or_create(session_id)

    async def _auto_deny(req: ApprovalRequest) -> bool:
        logger.warning(
            "voice/turn: auto-denying write tool %r (no voice approval UI)",
            req.name,
        )
        return False

    async def _gen():
        async for ev in handle.chat.send(
            transcript,
            mcp_bridge=bridge,
            thinking=False,
            approve_tool=_auto_deny,
            image_url=None,
        ):
            yield ev

    async def _on_complete(cancelled: bool) -> None:
        if cancelled:
            repair_after_cancel(handle.chat.messages)
        session = sessions.load_session(session_id)
        if session is not None:
            session.messages = list(handle.chat.messages)
            sessions.save_session(session)

    def _serialise(item) -> dict:
        if isinstance(item, ThinkingChunk):
            return {"event": "thinking", "content": item.content}
        if isinstance(item, ContentChunk):
            return {"event": "content", "content": item.content}
        if isinstance(item, SubAgentStart):
            return {"event": "subagent_start", "task": item.task, "tools": item.tools}
        if isinstance(item, SubAgentThinking):
            return {"event": "subagent_thinking", "content": item.content}
        if isinstance(item, SubAgentToolCall):
            return {
                "event": "subagent_tool_call",
                "name": item.name,
                "arguments": item.arguments,
                "result": item.result[:2000],
            }
        if isinstance(item, SubAgentScreenshot):
            return {
                "event": "subagent_screenshot",
                "step": item.step,
                "url": item.url,
                "duration": item.duration,
            }
        if isinstance(item, SubAgentDone):
            return {"event": "subagent_done", "result": item.result[:2000]}
        if isinstance(item, ToolCall):
            return {
                "event": "tool_call",
                "name": item.name,
                "arguments": item.arguments,
                "result": item.result[:2000],
            }
        if isinstance(item, StreamDone):
            return {"event": "stream_done"}
        if isinstance(item, UsageInfo):
            return {
                "event": "usage",
                "prompt_tokens": item.prompt_tokens,
                "completion_tokens": item.completion_tokens,
                "total_tokens": item.total_tokens,
                "context_window": item.context_window,
            }
        if isinstance(item, ApprovalRequest):
            return {"event": "approval_request", "name": item.name}
        return {"event": "unknown"}

    async def event_stream():
        # Queue subscription must be open BEFORE run_turn so we don't miss
        # the first events.
        async with handle.broadcaster.subscribe() as q:
            # Serialise against any concurrent text turn on the same session.
            async with handle.turn_lock:
                await handle.broadcaster.run_turn(_gen, on_complete=_on_complete)
                turn_task = handle.broadcaster.current_task
                try:
                    while True:
                        event = await q.get()
                        if event is END_OF_TURN:
                            yield f"data: {json.dumps({'event': 'done'})}\n\n"
                            break
                        if event is CANCELLED:
                            yield f"data: {json.dumps({'event': 'cancelled'})}\n\n"
                            break
                        yield f"data: {json.dumps(_serialise(event))}\n\n"
                finally:
                    # If we exit early — client disconnected, LiveKit
                    # invalidated preemptive generation, etc. — cancel the
                    # running turn before releasing the lock so the next
                    # request can run_turn cleanly. Without this, the task
                    # keeps streaming from Ollama in the background and the
                    # next request hits "turn already in progress".
                    if turn_task is not None and not turn_task.done():
                        turn_task.cancel()
                    if turn_task is not None:
                        try:
                            await turn_task
                        except (asyncio.CancelledError, Exception):
                            pass

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# --- Debug browser session (standalone, no AI) ---

@app.websocket("/ws/browser-debug")
async def browser_debug_ws(ws: WebSocket):
    """Standalone browser session for testing. Opens google.com, streams frames, accepts input."""
    await ws.accept()
    logger.info("Browser debug session started")

    from phanos.browser_agent import _start_chrome, _get_page_ws_url
    from phanos.browser_stream import BrowserStream

    chrome_proc = None
    stream = None

    try:
        # Start Chrome on a different port to avoid conflicts
        chrome_proc, cdp_http = await _start_chrome(port=9223)
        page_ws_url = await _get_page_ws_url(cdp_http)

        stream = BrowserStream(page_ws_url)
        await stream.start()

        # Navigate to google.com
        await stream._send("Page.navigate", {"url": "https://www.google.com"})
        logger.info("Browser debug: navigated to google.com")

        # Background: stream frames to frontend
        async def send_frames():
            while True:
                frame = await stream.get_frame()
                if frame is None:
                    break
                try:
                    await ws.send_text(json.dumps({
                        "type": "browser_frame",
                        "data": frame.data,
                        "timestamp": frame.timestamp,
                    }))
                except Exception:
                    break

        frame_task = asyncio.create_task(send_frames())

        # Main loop: receive user input and forward to browser
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            msg_type = msg.get("type", "")

            if msg_type == "browser_click":
                logger.info("Debug click: (%s, %s)", msg.get("x"), msg.get("y"))
                await stream.click(msg.get("x", 0), msg.get("y", 0))
            elif msg_type == "browser_type":
                logger.info("Debug type: %s", msg.get("text", "")[:20])
                await stream.type_text(msg.get("text", ""))
            elif msg_type == "browser_key":
                logger.info("Debug key: %s", msg.get("key"))
                await stream.key_press(msg.get("key", ""))
            elif msg_type == "browser_scroll":
                await stream.scroll(msg.get("x", 0), msg.get("y", 0), delta_y=msg.get("deltaY", -120))
            elif msg_type == "browser_mouse_move":
                await stream.mouse_move(msg.get("x", 0), msg.get("y", 0))
            elif msg_type == "browser_navigate":
                url = msg.get("url", "")
                if url:
                    await stream._send("Page.navigate", {"url": url})

    except WebSocketDisconnect:
        logger.info("Browser debug session disconnected")
    except Exception as e:
        logger.exception("Browser debug error")
    finally:
        if stream:
            try:
                await stream.stop()
            except Exception:
                pass
        if chrome_proc:
            try:
                chrome_proc.terminate()
                await asyncio.wait_for(chrome_proc.wait(), timeout=5)
            except Exception:
                try:
                    chrome_proc.kill()
                except Exception:
                    pass


# Serve frontend static files (must be after all routes)
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
elif LEGACY_STATIC.exists():
    app.mount("/", StaticFiles(directory=LEGACY_STATIC, html=True), name="frontend")


def run_web():
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)


if __name__ == "__main__":
    run_web()
