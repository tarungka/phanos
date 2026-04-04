"""FastAPI web server for Phanos chatbot."""

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from phanos.chat import Chat, ContentChunk, StreamDone, ThinkingChunk, ToolCall
from phanos.mcp_bridge import MCPBridge

FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent.parent / "frontend" / "dist"
LEGACY_STATIC = Path(__file__).parent / "static"

bridge = MCPBridge()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await bridge.connect()
    yield
    await bridge.disconnect()


app = FastAPI(title="Phanos", lifespan=lifespan)


@app.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    await ws.accept()
    chat = Chat()

    try:
        while True:
            data = await ws.receive_text()
            msg = json.loads(data)
            user_message = msg.get("message", "")

            if not user_message:
                continue

            if user_message == "/clear":
                chat.clear()
                await ws.send_text(json.dumps({"type": "info", "content": "Conversation cleared."}))
                continue

            if user_message == "/tools":
                names = bridge.tool_names()
                await ws.send_text(json.dumps({"type": "tools", "content": names}))
                continue

            thinking_enabled = msg.get("thinking", False)

            try:
                async for item in chat.send(user_message, mcp_bridge=bridge, thinking=thinking_enabled):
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
                    elif isinstance(item, ToolCall):
                        await ws.send_text(json.dumps({
                            "type": "tool_call",
                            "name": item.name,
                            "arguments": item.arguments,
                            "result": item.result[:2000],
                        }))
                    elif isinstance(item, StreamDone):
                        await ws.send_text(json.dumps({"type": "done"}))
            except Exception as e:
                await ws.send_text(json.dumps({
                    "type": "error",
                    "content": str(e),
                }))
    except WebSocketDisconnect:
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
