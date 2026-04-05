"""CDP-based browser frame streaming and user input forwarding."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

import websockets

logger = logging.getLogger(__name__)


@dataclass
class BrowserFrame:
    """A single video frame from the browser."""
    data: str       # base64 JPEG
    timestamp: float


class BrowserStream:
    """Connects to Chrome via CDP to capture screencast frames and forward user input."""

    def __init__(self, cdp_ws_url: str):
        self._cdp_url = cdp_ws_url
        self._ws: websockets.WebSocketClientProtocol | None = None
        self._frame_queue: asyncio.Queue[BrowserFrame | None] = asyncio.Queue(maxsize=5)
        self._running = False
        self._msg_id = 0
        self._receive_task: asyncio.Task | None = None

    async def start(self):
        """Connect to CDP and start screencast."""
        logger.info("Connecting BrowserStream to %s", self._cdp_url)
        self._ws = await websockets.connect(
            self._cdp_url,
            max_size=10 * 1024 * 1024,  # 10MB max frame size
            open_timeout=10,
        )
        self._running = True

        # Enable page events
        await self._send("Page.enable", {})

        # Start screencast
        await self._send("Page.startScreencast", {
            "format": "jpeg",
            "quality": 50,
            "maxWidth": 1280,
            "maxHeight": 720,
            "everyNthFrame": 2,
        })

        self._receive_task = asyncio.create_task(self._receive_loop())
        logger.info("BrowserStream started — screencast active")

    async def stop(self):
        """Stop screencast and disconnect."""
        self._running = False
        try:
            await self._send("Page.stopScreencast", {})
        except Exception:
            pass
        await self._frame_queue.put(None)  # sentinel
        if self._receive_task:
            self._receive_task.cancel()
            try:
                await self._receive_task
            except (asyncio.CancelledError, Exception):
                pass
        if self._ws:
            await self._ws.close()
        logger.info("BrowserStream stopped")

    async def get_frame(self) -> BrowserFrame | None:
        """Get the next frame. Returns None when stream ends."""
        return await self._frame_queue.get()

    # --- User input forwarding ---

    async def click(self, x: int, y: int, button: str = "left"):
        """Forward a mouse click at (x, y) to the browser."""
        # Must send mouseMoved first, then mousePressed, then mouseReleased
        # buttons bitmask: 1=left, 2=right, 4=middle
        buttons = 1 if button == "left" else 2 if button == "right" else 4
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": x, "y": y,
        })
        await self._send("Input.dispatchMouseEvent", {
            "type": "mousePressed",
            "x": x, "y": y,
            "button": button,
            "buttons": buttons,
            "clickCount": 1,
        })
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseReleased",
            "x": x, "y": y,
            "button": button,
            "buttons": 0,
            "clickCount": 1,
        })

    async def mouse_move(self, x: int, y: int):
        """Forward mouse movement."""
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": x, "y": y,
        })

    async def type_text(self, text: str):
        """Type text character by character."""
        for char in text:
            await self._send("Input.dispatchKeyEvent", {
                "type": "keyDown",
                "key": char,
            })
            await self._send("Input.dispatchKeyEvent", {
                "type": "char",
                "text": char,
            })
            await self._send("Input.dispatchKeyEvent", {
                "type": "keyUp",
                "key": char,
            })

    async def key_press(self, key: str, code: str = ""):
        """Press a key (Enter, Tab, Backspace, Escape, etc.)."""
        key_map = {
            "Enter": "\r", "Tab": "\t", "Backspace": "\b",
            "Escape": "\x1b", "Delete": "\x7f",
        }
        text = key_map.get(key, "")
        await self._send("Input.dispatchKeyEvent", {
            "type": "keyDown",
            "key": key,
            "code": code or key,
            "text": text,
        })
        if text:
            await self._send("Input.dispatchKeyEvent", {
                "type": "char",
                "text": text,
            })
        await self._send("Input.dispatchKeyEvent", {
            "type": "keyUp",
            "key": key,
            "code": code or key,
        })

    async def scroll(self, x: int, y: int, delta_x: int = 0, delta_y: int = -120):
        """Forward scroll wheel event."""
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseWheel",
            "x": x, "y": y,
            "deltaX": delta_x,
            "deltaY": delta_y,
        })

    # --- Internal ---

    async def _send(self, method: str, params: dict):
        if not self._ws:
            return
        self._msg_id += 1
        msg = json.dumps({"id": self._msg_id, "method": method, "params": params})
        try:
            await self._ws.send(msg)
        except Exception as e:
            logger.warning("CDP send failed: %s", e)

    async def _receive_loop(self):
        while self._running and self._ws:
            try:
                raw = await asyncio.wait_for(self._ws.recv(), timeout=5.0)
                msg = json.loads(raw)

                if msg.get("method") == "Page.screencastFrame":
                    params = msg["params"]
                    # Acknowledge the frame (required to receive next one)
                    await self._send("Page.screencastFrameAck", {
                        "sessionId": params["sessionId"],
                    })
                    frame = BrowserFrame(
                        data=params["data"],
                        timestamp=params["metadata"].get("timestamp", 0),
                    )
                    # Drop oldest if queue is full to maintain low latency
                    if self._frame_queue.full():
                        try:
                            self._frame_queue.get_nowait()
                        except asyncio.QueueEmpty:
                            pass
                    try:
                        self._frame_queue.put_nowait(frame)
                    except asyncio.QueueFull:
                        pass

            except asyncio.TimeoutError:
                continue
            except websockets.exceptions.ConnectionClosed:
                logger.info("CDP connection closed")
                break
            except Exception as e:
                if self._running:
                    logger.warning("CDP receive error: %s", e)
                    break

        # Signal end of stream
        try:
            self._frame_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
