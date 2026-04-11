"""Browser automation sub-agent using browser-use + CDP screencast."""

from __future__ import annotations

import asyncio
import base64
import logging
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from pathlib import Path

import httpx

from phanos.settings import get_settings
from phanos.browser_stream import BrowserStream, BrowserFrame

logger = logging.getLogger(__name__)

SCREENSHOTS_DIR = Path("data/screenshots")
CHROME_PROFILE_DIR = Path("data/chrome-profile")


@dataclass
class BrowserStep:
    """A completed browser step with details."""
    screenshot: str  # URL path to saved screenshot
    action: str
    thinking: str
    step: int
    url: str
    duration: float


@dataclass
class BrowserLog:
    """A real-time log line from the browser agent."""
    message: str
    level: str


@dataclass
class BrowserLiveFrame:
    """A live screencast frame for real-time viewing."""
    data: str       # base64 JPEG
    timestamp: float


@dataclass
class BrowserDone:
    """Browser agent completed."""
    result: str


@dataclass
class BrowserStreamReady:
    """Signals that the browser stream is ready for user interaction."""
    cdp_page_url: str
    stream: BrowserStream  # reference for input forwarding


class BrowserBusyError(RuntimeError):
    """Raised when a second agent tries to run against a PersistentBrowser that is already executing one."""


class PersistentBrowser:
    """A long-lived Chrome + CDP screencast owned per chat session.

    Unlike the legacy run_browser_task generator, Chrome stays alive after an
    agent run completes. The caller owns explicit create() / close() lifecycle.
    """

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.chrome_proc: asyncio.subprocess.Process | None = None
        self.cdp_http: str = ""
        self.page_ws_url: str = ""
        self.stream: BrowserStream | None = None
        self._busy: bool = False
        self._frame_task: asyncio.Task | None = None
        self._last_frame: BrowserFrame | None = None
        self.frame_queue: asyncio.Queue = asyncio.Queue(maxsize=4)
        self._closed = False
        self._chrome_port: int = 0

    @classmethod
    async def create(cls, session_id: str) -> "PersistentBrowser":
        """Start Chrome + CDP screencast. Returns a ready-to-use instance."""
        pb = cls(session_id)
        pb._chrome_port = _allocate_chrome_port()
        pb.chrome_proc, pb.cdp_http = await _start_chrome(pb._chrome_port, headless=get_settings().browser.headless)
        pb.page_ws_url = await _get_page_ws_url(pb.cdp_http)
        pb.stream = BrowserStream(pb.page_ws_url)
        await pb.stream.start()

        async def _drain():
            while True:
                frame = await pb.stream.get_frame()  # type: ignore[union-attr]
                if frame is None:
                    break
                pb._last_frame = frame
                if pb.frame_queue.full():
                    try:
                        pb.frame_queue.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                try:
                    pb.frame_queue.put_nowait(frame)
                except asyncio.QueueFull:
                    pass

        pb._frame_task = asyncio.create_task(_drain())
        logger.info("PersistentBrowser created for session %s on port %d", session_id, pb._chrome_port)
        return pb

    async def close(self) -> None:
        """Tear down Chrome + stream. Idempotent."""
        if self._closed:
            return
        self._closed = True

        if self._frame_task:
            self._frame_task.cancel()
            try:
                await self._frame_task
            except (asyncio.CancelledError, Exception):
                pass

        if self.stream:
            try:
                await self.stream.stop()
            except Exception:
                pass

        if self.chrome_proc:
            try:
                self.chrome_proc.terminate()
                await asyncio.wait_for(self.chrome_proc.wait(), timeout=5)
            except Exception:
                try:
                    self.chrome_proc.kill()
                except Exception:
                    pass

        _used_ports.discard(self._chrome_port)
        try:
            self.frame_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        logger.info("PersistentBrowser closed for session %s", self.session_id)

    async def run_agent(
        self,
        task: str,
    ) -> AsyncGenerator[BrowserStep | BrowserLog | BrowserDone, None]:
        """Run one browser-use Agent pass against the already-live Chrome.

        Sets _busy=True for the duration. Raises BrowserBusyError if another
        agent is already running. Chrome stays alive after this completes —
        callers control lifecycle via create()/close().
        """
        if self._busy:
            raise BrowserBusyError(f"Browser for session {self.session_id} is already running an agent")
        if self._closed or self.chrome_proc is None:
            raise RuntimeError("PersistentBrowser is closed")

        from browser_use import Agent, Browser, ChatOpenAI

        s = get_settings()
        api_key = s.api_keys.openai
        if not api_key:
            raise RuntimeError("OpenAI API key not set. Configure it in Settings → API Keys or OPENAI_API_KEY env var.")

        llm = ChatOpenAI(model=s.browser.model, api_key=api_key, timeout=60.0)
        browser = Browser(cdp_url=self.cdp_http)

        agent = Agent(
            task=task,
            llm=llm,
            browser=browser,
            use_vision=True,
            max_actions_per_step=s.browser.max_actions_per_step,
            extend_system_message=(
                "IMPORTANT RULES:\n"
                "1. Do EXACTLY what the task asks — nothing more, nothing less.\n"
                "2. When asked to SEARCH for something, find the search bar/input field, click it, "
                "type the search query, and press Enter. Do NOT click category links or browse manually.\n"
                "3. Once the task is completed, call the done action IMMEDIATELY.\n"
                "4. Do NOT click on search results, do NOT navigate further, do NOT explore "
                "unless the task explicitly asks you to.\n"
                "5. If you find yourself clicking through menus or categories instead of searching, STOP — "
                "go back and use the search bar instead.\n"
                "6. NEVER claim a task is done if you haven't actually performed the requested action."
            ),
        )

        event_queue: asyncio.Queue = asyncio.Queue()
        log_handler = _QueueLogHandler(event_queue, asyncio.get_event_loop())
        log_handler.setLevel(logging.INFO)
        bu_logger = logging.getLogger("browser_use")
        bu_logger.addHandler(log_handler)

        step_count = 0
        run_id = str(uuid.uuid4())[:8]

        async def on_step_end(agent_instance):
            nonlocal step_count
            step_count += 1
            last = agent_instance.history.history[-1] if agent_instance.history.history else None

            screenshot_url = ""
            try:
                screenshots = agent_instance.history.screenshots(n_last=1, return_none_if_not_screenshot=False)
                if screenshots and screenshots[0]:
                    screenshot_url = _save_screenshot(screenshots[0], run_id, step_count)
            except Exception:
                pass

            action_desc = _format_actions(last.model_output) if last and last.model_output else f"Step {step_count}"
            thinking = _format_thinking(last.model_output, last.result, last.metadata) if last else ""
            current_url = last.state.url if last and last.state else ""
            duration = 0.0
            try:
                if last and last.metadata and last.metadata.step_end_time and last.metadata.step_start_time:
                    duration = last.metadata.step_end_time - last.metadata.step_start_time
            except Exception:
                pass

            await event_queue.put(BrowserStep(
                screenshot=screenshot_url,
                action=action_desc,
                thinking=thinking,
                step=step_count,
                url=current_url,
                duration=duration,
            ))

        async def _run_agent_inner():
            try:
                history = await agent.run(max_steps=s.browser.max_steps, on_step_end=on_step_end)
                result = history.final_result() if history else "Browser task completed"
                await event_queue.put(BrowserDone(result=result or "Browser task completed"))
            except Exception as e:
                logger.exception("Browser agent failed")
                await event_queue.put(BrowserDone(result=f"Browser agent error: {e}"))
            finally:
                bu_logger.removeHandler(log_handler)
                await event_queue.put(None)  # sentinel

        self._busy = True
        agent_task = asyncio.create_task(_run_agent_inner())
        try:
            while True:
                event = await event_queue.get()
                if event is None:
                    break
                yield event
            await agent_task
        finally:
            self._busy = False


def _save_screenshot(b64_data: str, session_id: str, step: int) -> str:
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    filename = f"{session_id}_step{step}.jpg"
    filepath = SCREENSHOTS_DIR / filename
    try:
        img_bytes = base64.b64decode(b64_data)
        filepath.write_bytes(img_bytes)
        return f"/api/screenshots/{filename}"
    except Exception as e:
        logger.warning("Failed to save screenshot: %s", e)
        return ""


def _format_actions(model_output) -> str:
    if not model_output or not model_output.action:
        return ""
    lines = []
    for action in model_output.action:
        try:
            action_dict = action.model_dump(exclude_unset=True, exclude_none=True)
            for action_type, params in action_dict.items():
                if action_type == "click_element":
                    lines.append(f"Click element #{params.get('index', '?')}")
                elif action_type == "input_text":
                    lines.append(f'Type "{params.get("text", "")}" into element #{params.get("index", "?")}')
                elif action_type in ("go_to_url", "navigate"):
                    lines.append(f"Navigate to {params.get('url', '')}")
                elif action_type == "scroll_down":
                    lines.append("Scroll down")
                elif action_type == "scroll_up":
                    lines.append("Scroll up")
                elif action_type == "go_back":
                    lines.append("Go back")
                elif action_type == "done":
                    lines.append(f"Done: {params.get('text', '')}")
                elif action_type == "extract_page_content":
                    lines.append("Extract page content")
                elif action_type == "send_keys":
                    lines.append(f"Press keys: {params.get('keys', '')}")
                else:
                    lines.append(f"{action_type}: {params}")
        except Exception:
            lines.append(str(action))
    return "\n".join(lines)


def _format_thinking(model_output, results, metadata) -> str:
    parts = []
    try:
        if model_output and hasattr(model_output, 'current_state') and model_output.current_state:
            cs = model_output.current_state
            if getattr(cs, 'evaluation_previous_goal', None):
                parts.append(f"✓ Eval: {cs.evaluation_previous_goal}")
            if getattr(cs, 'memory', None):
                parts.append(f"📝 Memory: {cs.memory}")
            if getattr(cs, 'next_goal', None):
                parts.append(f"🎯 Next: {cs.next_goal}")
    except Exception:
        pass
    try:
        if results:
            for i, r in enumerate(results):
                if r.error:
                    parts.append(f"❌ Action {i+1} failed: {r.error}")
                elif r.extracted_content:
                    parts.append(f"📄 Extracted: {r.extracted_content[:200]}")
    except Exception:
        pass
    try:
        if metadata and hasattr(metadata, 'step_end_time') and metadata.step_end_time and metadata.step_start_time:
            parts.append(f"⏱ Step took {metadata.step_end_time - metadata.step_start_time:.1f}s")
    except Exception:
        pass
    return "\n".join(parts)


class _QueueLogHandler(logging.Handler):
    def __init__(self, queue: asyncio.Queue, loop: asyncio.AbstractEventLoop):
        super().__init__()
        self._queue = queue
        self._loop = loop

    def emit(self, record: logging.LogRecord):
        msg = record.getMessage()
        if any(skip in msg for skip in ["HTTP Request:", "pypi.org", "version", "Did the Agent"]):
            return
        level = "error" if record.levelno >= logging.ERROR else "warning" if record.levelno >= logging.WARNING else "info"
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, BrowserLog(message=msg.strip(), level=level))
        except Exception:
            pass


async def _find_chrome_binary() -> str:
    """Find the Chrome/Chromium binary path."""
    for name in ["chromium-browser", "chromium", "google-chrome", "chrome"]:
        proc = await asyncio.create_subprocess_exec(
            "which", name, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            return stdout.decode().strip()
    # Try Playwright's bundled Chromium
    import subprocess
    result = subprocess.run(["python", "-m", "playwright", "install", "--dry-run", "chromium"],
                          capture_output=True, text=True)
    # Fallback: use playwright's internal path
    try:
        from playwright._impl._driver import compute_driver_executable
        driver = compute_driver_executable()
        # Playwright stores browsers in a known location
        import glob
        paths = glob.glob("/home/*/.cache/ms-playwright/chromium-*/chrome-linux/chrome")
        paths += glob.glob("/root/.cache/ms-playwright/chromium-*/chrome-linux/chrome")
        if paths:
            return paths[0]
    except Exception:
        pass
    raise RuntimeError("Chrome/Chromium not found. Install with: playwright install chromium")


_used_ports: set[int] = set()


def _allocate_chrome_port(start: int = 9222) -> int:
    """Pick a free port in the 9222-9322 range, avoiding already-used ports."""
    port = start
    while port in _used_ports:
        port += 1
        if port > start + 100:
            raise RuntimeError("No free Chrome debug ports available")
    _used_ports.add(port)
    return port


async def _start_chrome(port: int = 9222, headless: bool = True) -> tuple[asyncio.subprocess.Process, str]:
    """Start Chrome with remote debugging and return (process, cdp_url)."""
    # Find a free port
    while port in _used_ports:
        port += 1
    # Also check if port is already in use by another process
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
            if resp.status_code == 200:
                # Port already in use — skip
                port += 1
    except Exception:
        pass  # Port is free

    _used_ports.add(port)
    chrome_bin = await _find_chrome_binary()
    logger.info("Starting Chrome: %s on port %d (headless=%s)", chrome_bin, port, headless)

    # Persistent profile keeps cookies/logins across sessions
    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    profile_path = str(CHROME_PROFILE_DIR.resolve())

    headless_flags = ["--headless=new"] if headless else []

    proc = await asyncio.create_subprocess_exec(
        chrome_bin,
        *headless_flags,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_path}",
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--window-size=1280,720",
        "--no-first-run",
        "--no-default-browser-check",
        # Anti-bot-detection flags
        "--disable-blink-features=AutomationControlled",
        '--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )

    # Wait for Chrome to be ready
    cdp_http = f"http://127.0.0.1:{port}"
    for _ in range(30):
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get(f"{cdp_http}/json/version", timeout=1.0)
                if resp.status_code == 200:
                    logger.info("Chrome ready at %s", cdp_http)
                    return proc, cdp_http
        except Exception:
            await asyncio.sleep(0.5)

    proc.kill()
    raise RuntimeError("Chrome failed to start within 15 seconds")


async def _get_page_ws_url(cdp_http: str) -> str:
    """Get the WebSocket URL of the first page."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{cdp_http}/json")
        pages = resp.json()
        if not pages:
            # Create a new tab
            resp = await client.put(f"{cdp_http}/json/new?about:blank")
            pages = [resp.json()]
        for page in pages:
            if page.get("type") == "page":
                return page["webSocketDebuggerUrl"]
        return pages[0]["webSocketDebuggerUrl"]


async def run_browser_task(
    task: str,
) -> AsyncGenerator[BrowserStep | BrowserLog | BrowserLiveFrame | BrowserStreamReady | BrowserDone, None]:
    """Run a browser automation task with live streaming."""
    from browser_use import Agent, Browser, ChatOpenAI

    s = get_settings()
    model = s.browser.model
    api_key = s.api_keys.openai
    headless = s.browser.headless
    max_steps = s.browser.max_steps
    max_actions = s.browser.max_actions_per_step

    logger.info("Starting browser task: %s (model: %s)", task[:100], model)

    if not api_key:
        raise RuntimeError("OpenAI API key not set. Configure it in Settings → API Keys.")

    llm = ChatOpenAI(model=model, api_key=api_key, timeout=60.0)

    # Start Chrome externally so we can attach both browser-use AND our screencast
    chrome_port = 9222
    chrome_proc = None
    stream: BrowserStream | None = None
    frame_task: asyncio.Task | None = None

    event_queue: asyncio.Queue = asyncio.Queue()

    try:
        # Start Chrome
        chrome_proc, cdp_http = await _start_chrome(chrome_port, headless=headless)

        # Get the page WebSocket URL for our screencast
        page_ws_url = await _get_page_ws_url(cdp_http)
        logger.info("Page WebSocket: %s", page_ws_url)

        # Start screencast stream
        stream = BrowserStream(page_ws_url)
        await stream.start()

        yield BrowserStreamReady(cdp_page_url=page_ws_url, stream=stream)

        # Stream live frames in background
        async def frame_streamer():
            while True:
                frame = await stream.get_frame()
                if frame is None:
                    break
                await event_queue.put(BrowserLiveFrame(data=frame.data, timestamp=frame.timestamp))

        frame_task = asyncio.create_task(frame_streamer())

        # Connect browser-use to the same Chrome
        browser = Browser(cdp_url=cdp_http)

        agent = Agent(
            task=task,
            llm=llm,
            browser=browser,
            use_vision=True,
            max_actions_per_step=max_actions,
            extend_system_message=(
                "IMPORTANT RULES:\n"
                "1. Do EXACTLY what the task asks — nothing more, nothing less.\n"
                "2. When asked to SEARCH for something, find the search bar/input field, click it, "
                "type the search query, and press Enter. Do NOT click category links or browse manually.\n"
                "3. Once the task is completed, call the done action IMMEDIATELY.\n"
                "4. Do NOT click on search results, do NOT navigate further, do NOT explore "
                "unless the task explicitly asks you to.\n"
                "5. If you find yourself clicking through menus or categories instead of searching, STOP — "
                "go back and use the search bar instead.\n"
                "6. NEVER claim a task is done if you haven't actually performed the requested action."
            ),
        )

        # Capture browser-use logs
        log_handler = _QueueLogHandler(event_queue, asyncio.get_event_loop())
        log_handler.setLevel(logging.INFO)
        bu_logger = logging.getLogger("browser_use")
        bu_logger.addHandler(log_handler)

        step_count = 0
        session_id = str(uuid.uuid4())[:8]

        async def on_step_end(agent_instance):
            nonlocal step_count
            step_count += 1

            last = agent_instance.history.history[-1] if agent_instance.history.history else None

            screenshot_url = ""
            try:
                screenshots = agent_instance.history.screenshots(n_last=1, return_none_if_not_screenshot=False)
                if screenshots and screenshots[0]:
                    screenshot_url = _save_screenshot(screenshots[0], session_id, step_count)
            except Exception:
                pass

            action_desc = _format_actions(last.model_output) if last and last.model_output else f"Step {step_count}"
            thinking = _format_thinking(last.model_output, last.result, last.metadata) if last else ""
            current_url = last.state.url if last and last.state else ""
            duration = 0.0
            try:
                if last and last.metadata and last.metadata.step_end_time and last.metadata.step_start_time:
                    duration = last.metadata.step_end_time - last.metadata.step_start_time
            except Exception:
                pass

            await event_queue.put(BrowserStep(
                screenshot=screenshot_url,
                action=action_desc,
                thinking=thinking,
                step=step_count,
                url=current_url,
                duration=duration,
            ))

        # Run agent in background
        async def run_agent():
            try:
                history = await agent.run(max_steps=max_steps, on_step_end=on_step_end)
                result = history.final_result() if history else "Browser task completed"
                await event_queue.put(BrowserDone(result=result or "Browser task completed"))
            except Exception as e:
                logger.exception("Browser agent failed")
                await event_queue.put(BrowserDone(result=f"Browser agent error: {e}"))
            finally:
                bu_logger.removeHandler(log_handler)
                await event_queue.put(None)  # sentinel

        agent_task = asyncio.create_task(run_agent())

        # Yield events from queue
        while True:
            event = await event_queue.get()
            if event is None:
                break
            yield event

        await agent_task

    finally:
        # Cleanup
        if stream:
            try:
                await stream.stop()
            except Exception:
                pass
        if frame_task:
            frame_task.cancel()
        if chrome_proc:
            try:
                chrome_proc.terminate()
                await asyncio.wait_for(chrome_proc.wait(), timeout=5)
            except Exception:
                try:
                    chrome_proc.kill()
                except Exception:
                    pass
            _used_ports.discard(chrome_port)
