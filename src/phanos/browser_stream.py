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

        # Enable page events and runtime for JS evaluation
        await self._send("Page.enable", {})
        await self._send("Runtime.enable", {})
        await self._start_screencast()

        self._receive_task = asyncio.create_task(self._receive_loop())
        logger.info("BrowserStream started — screencast active")

    async def _start_screencast(self) -> None:
        """(Re-)issue Page.startScreencast. Called on connect AND after every
        cross-origin navigation, since Chrome silently drops the screencast
        subscription on top-frame navigations to a different origin."""
        await self._send("Page.startScreencast", {
            "format": "jpeg",
            "quality": 50,
            "maxWidth": 1280,
            "maxHeight": 720,
            "everyNthFrame": 2,
        })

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
        await asyncio.sleep(0.02)
        await self._send("Input.dispatchMouseEvent", {
            "type": "mousePressed",
            "x": x, "y": y,
            "button": button,
            "buttons": buttons,
            "clickCount": 1,
        })
        await asyncio.sleep(0.05)
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseReleased",
            "x": x, "y": y,
            "button": button,
            "buttons": 0,
            "clickCount": 1,
        })
        # Fallback: JS click for sites where CDP mouse events don't trigger handlers
        # (common with Google, React apps, and other complex SPAs)
        await asyncio.sleep(0.03)
        await self._send("Runtime.evaluate", {
            "expression": f"""
                (function() {{
                    var el = document.elementFromPoint({x}, {y});
                    if (el) {{
                        el.focus();
                        el.click();
                    }}
                }})()
            """,
        })

    async def mouse_move(self, x: int, y: int):
        """Forward mouse movement."""
        await self._send("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": x, "y": y,
        })

    async def type_text(self, text: str):
        """Type text character by character with realistic timing."""
        for char in text:
            code = ord(char)
            await self._send("Input.dispatchKeyEvent", {
                "type": "keyDown",
                "key": char,
                "windowsVirtualKeyCode": code,
                "nativeVirtualKeyCode": code,
            })
            await self._send("Input.dispatchKeyEvent", {
                "type": "char",
                "text": char,
                "key": char,
                "windowsVirtualKeyCode": code,
                "nativeVirtualKeyCode": code,
            })
            await self._send("Input.dispatchKeyEvent", {
                "type": "keyUp",
                "key": char,
                "windowsVirtualKeyCode": code,
                "nativeVirtualKeyCode": code,
            })
            await asyncio.sleep(0.015)

    async def key_press(self, key: str, code: str = ""):
        """Press a key (Enter, Tab, Backspace, Escape, etc.)."""
        # Map key names to text characters and virtual key codes
        _KEY_INFO: dict[str, tuple[str, int, str]] = {
            # key: (text, virtualKeyCode, code)
            "Enter":      ("\r",   13, "Enter"),
            "Tab":        ("\t",    9, "Tab"),
            "Backspace":  ("\b",    8, "Backspace"),
            "Escape":     ("\x1b", 27, "Escape"),
            "Delete":     ("\x7f", 46, "Delete"),
            "ArrowUp":    ("",     38, "ArrowUp"),
            "ArrowDown":  ("",     40, "ArrowDown"),
            "ArrowLeft":  ("",     37, "ArrowLeft"),
            "ArrowRight": ("",     39, "ArrowRight"),
            "Home":       ("",     36, "Home"),
            "End":        ("",     35, "End"),
            "PageUp":     ("",     33, "PageUp"),
            "PageDown":   ("",     34, "PageDown"),
            " ":          (" ",    32, "Space"),
        }
        text, vk, key_code = _KEY_INFO.get(key, ("", 0, code or key))
        key_code = code or key_code

        base = {
            "key": key,
            "code": key_code,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
        }
        await self._send("Input.dispatchKeyEvent", {**base, "type": "keyDown", "text": text})
        if text:
            await asyncio.sleep(0.01)
            await self._send("Input.dispatchKeyEvent", {
                "type": "char", "text": text, "key": key,
                "windowsVirtualKeyCode": vk, "nativeVirtualKeyCode": vk,
            })
        await asyncio.sleep(0.01)
        await self._send("Input.dispatchKeyEvent", {**base, "type": "keyUp"})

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
                method = msg.get("method")

                if method == "Page.screencastFrame":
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
                    continue

                if method == "Page.frameNavigated":
                    # When the top frame navigates (especially cross-origin)
                    # Chrome silently kills our screencast. Re-issue it so
                    # frames keep flowing on the new page.
                    params = msg.get("params", {})
                    frame_info = params.get("frame", {})
                    if not frame_info.get("parentId"):  # top frame only
                        url = frame_info.get("url", "")
                        logger.debug("CDP top-frame navigated to %s — re-starting screencast", url[:120])
                        try:
                            await self._start_screencast()
                        except Exception as e:
                            logger.warning("CDP failed to re-start screencast after navigation: %s", e)
                    continue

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
