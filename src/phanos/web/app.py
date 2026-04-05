"""FastAPI web server for Phanos chatbot."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from phanos.chat import (
    ApprovalRequest, Chat, ContentChunk, StreamDone, SubAgentDone,
    SubAgentStart, SubAgentThinking, SubAgentToolCall, ThinkingChunk, ToolCall, UsageInfo,
)
from phanos.mcp_bridge import MCPBridge
from phanos import sessions

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent.parent / "frontend" / "dist"
LEGACY_STATIC = Path(__file__).parent / "static"

bridge = MCPBridge()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bridge.connect()
    yield
    await bridge.disconnect()


app = FastAPI(title="Phanos", lifespan=lifespan)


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


# --- WebSocket chat ---

@app.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    await ws.accept()
    chat = Chat()
    current_session: sessions.SessionData | None = None

    async def approve_tool(req: ApprovalRequest) -> bool:
        """Send approval request to frontend and wait for response via WS."""
        await ws.send_text(json.dumps({
            "type": "approval_request",
            "tool_call_id": req.tool_call_id,
            "name": req.name,
            "arguments": req.arguments,
        }))
        # Block here waiting for the approval response from the frontend.
        # This works because we're inside the send() generator which is being
        # iterated by the main loop — the main loop is awaiting us, so we can
        # receive directly.
        while True:
            resp_data = await ws.receive_text()
            resp = json.loads(resp_data)
            if resp.get("type") == "approval_response":
                return resp.get("approved", False)
            # Ignore other messages while waiting for approval

    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)

            # Handle session loading
            if msg.get("type") == "load_session":
                session_id = msg.get("session_id", "")
                session = sessions.load_session(session_id)
                if session:
                    current_session = session
                    chat = Chat()
                    chat._messages = list(session.messages)
                    await ws.send_text(json.dumps({
                        "type": "session_loaded",
                        "session_id": session.meta.id,
                        "messages": session.messages,
                    }))
                continue

            # Handle new session creation
            if msg.get("type") == "new_session":
                current_session = sessions.create_session(msg.get("title", "New conversation"))
                chat = Chat()
                await ws.send_text(json.dumps({
                    "type": "session_created",
                    "session_id": current_session.meta.id,
                }))
                continue

            user_message = msg.get("message", "")
            if not user_message:
                continue

            if user_message == "/clear":
                chat.clear()
                if current_session:
                    current_session.messages = list(chat.messages)
                    sessions.save_session(current_session)
                await ws.send_text(json.dumps({"type": "info", "content": "Conversation cleared."}))
                continue

            if user_message == "/tools":
                names = bridge.tool_names()
                await ws.send_text(json.dumps({"type": "tools", "content": names}))
                continue

            thinking_enabled = msg.get("thinking", False)

            try:
                async for item in chat.send(
                    user_message,
                    mcp_bridge=bridge,
                    thinking=thinking_enabled,
                    approve_tool=approve_tool,
                ):
                    if isinstance(item, ThinkingChunk):
                        await ws.send_text(json.dumps({
                            "type": "thinking",
                            "content": item.content,
                        }))
                    elif isinstance(item, ContentChunk):
                        await ws.send_text(json.dumps({
                            "type": "token",
                            "content": item.content,
                        }))
                    elif isinstance(item, SubAgentStart):
                        await ws.send_text(json.dumps({
                            "type": "subagent_start",
                            "task": item.task,
                            "tools": item.tools,
                        }))
                    elif isinstance(item, SubAgentThinking):
                        await ws.send_text(json.dumps({
                            "type": "subagent_thinking",
                            "content": item.content,
                        }))
                    elif isinstance(item, SubAgentToolCall):
                        await ws.send_text(json.dumps({
                            "type": "subagent_tool_call",
                            "name": item.name,
                            "arguments": item.arguments,
                            "result": item.result[:2000],
                        }))
                    elif isinstance(item, SubAgentDone):
                        await ws.send_text(json.dumps({
                            "type": "subagent_done",
                            "result": item.result[:2000],
                        }))
                    elif isinstance(item, ApprovalRequest):
                        pass  # Already sent inside approve_tool callback
                    elif isinstance(item, ToolCall):
                        await ws.send_text(json.dumps({
                            "type": "tool_call",
                            "name": item.name,
                            "arguments": item.arguments,
                            "result": item.result[:2000],
                        }))
                    elif isinstance(item, StreamDone):
                        await ws.send_text(json.dumps({"type": "done"}))
                    elif isinstance(item, UsageInfo):
                        await ws.send_text(json.dumps({
                            "type": "usage",
                            "prompt_tokens": item.prompt_tokens,
                            "completion_tokens": item.completion_tokens,
                            "total_tokens": item.total_tokens,
                            "context_window": item.context_window,
                        }))
                        if chat.needs_compaction(item.prompt_tokens):
                            try:
                                summary, saved = await chat.compact()
                                if saved > 0:
                                    await ws.send_text(json.dumps({
                                        "type": "compacted",
                                        "summary": summary[:500],
                                        "tokens_saved": saved,
                                    }))
                            except Exception:
                                pass

                # Auto-save session after each exchange
                if current_session:
                    current_session.messages = list(chat.messages)
                    if current_session.meta.title == "New conversation" and user_message:
                        current_session.meta.title = user_message[:60]
                    sessions.save_session(current_session)

            except Exception as e:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "content": str(e),
                }))
    except WebSocketDisconnect:
        if current_session:
            current_session.messages = list(chat.messages)
            sessions.save_session(current_session)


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
