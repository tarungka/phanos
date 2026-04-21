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
from phanos.paths import SCREENSHOTS_DIR, CHROME_PROFILE_DIR

logger = logging.getLogger("phanos.browser")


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
        self._watch_task: asyncio.Task | None = None
        self._last_frame: BrowserFrame | None = None
        self.frame_queue: asyncio.Queue = asyncio.Queue(maxsize=4)
        self._closed = False
        self._chrome_port: int = 0

    async def _drain_loop(self) -> None:
        """Pump frames from the active BrowserStream into our shared frame_queue.

        Stops when the current stream emits a None sentinel (which happens
        whenever stream.stop() is called or the CDP connection drops). On a
        target swap we cancel and re-spawn this task to follow the new stream.
        """
        while True:
            stream = self.stream
            if stream is None:
                return
            frame = await stream.get_frame()
            if frame is None:
                return
            self._last_frame = frame
            if self.frame_queue.full():
                try:
                    self.frame_queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                self.frame_queue.put_nowait(frame)
            except asyncio.QueueFull:
                pass

    async def _watch_active_page(self, interval: float = 2.0) -> None:
        """Poll Chrome's /json endpoint for the currently-active page target.

        If Chrome rotates page targets (cross-origin redirect, popup, new tab),
        the original screencast subscription is on a stale target and frames
        stop flowing. We detect that here, swap to the new target's WS URL,
        and re-spawn the drain task. Runs until close() cancels the task.
        """
        while not self._closed:
            try:
                await asyncio.sleep(interval)
                if self._closed:
                    return
                async with httpx.AsyncClient(timeout=2.0) as client:
                    resp = await client.get(f"{self.cdp_http}/json")
                    pages = resp.json()
                # Pick the first non-extension page target
                target = None
                for p in pages:
                    if p.get("type") == "page" and not p.get("url", "").startswith("chrome-extension://"):
                        target = p
                        break
                if not target:
                    continue
                new_ws = target.get("webSocketDebuggerUrl", "")
                if not new_ws or new_ws == self.page_ws_url:
                    continue
                logger.info(
                    "PersistentBrowser %s: target rotated %s → %s (url=%s)",
                    self.session_id,
                    self.page_ws_url.split("/")[-1] if self.page_ws_url else "?",
                    new_ws.split("/")[-1],
                    target.get("url", ""),
                )
                # Stop old stream + drain task, spin up new one
                old_stream = self.stream
                self.page_ws_url = new_ws
                self.stream = BrowserStream(new_ws)
                try:
                    await self.stream.start()
                except Exception as e:
                    logger.warning("PersistentBrowser %s: failed to attach to new target: %s", self.session_id, e)
                    self.stream = old_stream
                    continue
                if self._frame_task:
                    self._frame_task.cancel()
                    try:
                        await self._frame_task
                    except (asyncio.CancelledError, Exception):
                        pass
                if old_stream is not None:
                    try:
                        await old_stream.stop()
                    except Exception:
                        pass
                self._frame_task = asyncio.create_task(self._drain_loop())
            except asyncio.CancelledError:
                return
            except Exception as e:
                logger.debug("PersistentBrowser %s: target watcher iteration failed: %s", self.session_id, e)

    @classmethod
    async def create(cls, session_id: str) -> "PersistentBrowser":
        """Start Chrome + CDP screencast. Returns a ready-to-use instance."""
        pb = cls(session_id)
        pb._chrome_port = _allocate_chrome_port()
        pb.chrome_proc, pb.cdp_http = await _start_chrome(pb._chrome_port, headless=get_settings().browser.headless)
        pb.page_ws_url = await _get_page_ws_url(pb.cdp_http)
        pb.stream = BrowserStream(pb.page_ws_url)
        await pb.stream.start()

        pb._frame_task = asyncio.create_task(pb._drain_loop())
        pb._watch_task = asyncio.create_task(pb._watch_active_page())
        logger.info("PersistentBrowser created for session %s on port %d", session_id, pb._chrome_port)
        return pb

    async def close(self) -> None:
        """Tear down Chrome + stream. Idempotent."""
        if self._closed:
            return
        self._closed = True

        if self._watch_task:
            self._watch_task.cancel()
            try:
                await self._watch_task
            except (asyncio.CancelledError, Exception):
                pass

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
        # Make room for the sentinel so consumers unblock cleanly
        if self.frame_queue.full():
            try:
                self.frame_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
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
                "6. NEVER claim a task is done (with normal wording) if you haven't actually performed "
                "the requested action. The only exception is the HUMAN-ONLY rule below.\n"
                "\n"
                "HUMAN-ONLY STEPS:\n"
                "If you reach a step that only the user can perform — OTP verification, password entry, "
                "captcha, 2FA, phone-number confirmation, payment-method confirmation, or any identity "
                "challenge — DO NOT SKIP IT, DO NOT GIVE UP, DO NOT NAVIGATE AWAY to some other page. "
                "Instead, call the `done` action IMMEDIATELY with a text that starts with the EXACT token "
                "[AWAIT_USER] followed by one sentence describing what the user needs to do.\n"
                "\n"
                "Examples of correct [AWAIT_USER] messages:\n"
                "  [AWAIT_USER] OTP required: enter the 6-digit code sent to your phone, then tell me to continue.\n"
                "  [AWAIT_USER] Password required: type your Google password, then tell me to continue.\n"
                "  [AWAIT_USER] Captcha present: solve the captcha, then tell me to continue.\n"
                "\n"
                "Never invent OTPs, passwords, or verification codes. Never click Back, Cancel, Skip, "
                "or navigate to a different page to avoid a human-only challenge. The user will take "
                "manual control of the browser, complete the step, and tell you to continue — at which "
                "point a new agent run will pick up from the post-challenge state.\n"
                "\n"
                "GARBAGE-TASK REFUSAL:\n"
                "If the task you receive is empty, contains only JSON (e.g. '{\"tools\": [\"browser\"]}'), "
                "is a raw category name like 'browser', contains unresolved placeholders like "
                "'[original task]', or does not describe a concrete action with a URL, search query, "
                "form interaction, or page question — DO NOT GUESS, DO NOT SEARCH FOR SOMETHING RELATED, "
                "DO NOT NAVIGATE ANYWHERE. Instead, call the `done` action IMMEDIATELY with text that "
                "starts with the EXACT token [BAD_TASK] followed by a one-sentence explanation of what "
                "is wrong with the task.\n"
                "\n"
                "Examples of tasks that MUST be refused with [BAD_TASK]:\n"
                "  '{\"tools\": [\"browser\"]}'  → [BAD_TASK] Received JSON object instead of a task description.\n"
                "  ''                            → [BAD_TASK] Task string is empty.\n"
                "  'browser'                     → [BAD_TASK] Task is a category name, not an instruction.\n"
                "  '[original task]'             → [BAD_TASK] Task contains an unresolved placeholder.\n"
                "  'do something'                → [BAD_TASK] Task has no concrete goal, URL, or action.\n"
                "\n"
                "A valid task always has at least one of: an explicit URL, a search query, a named "
                "action verb (navigate / search / click / type / log-in), or a question about a specific "
                "page. When in doubt, refuse — the coordinator will retry with a better-formed task."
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

            logger.info(
                "browser step=%d action=%r url=%s duration=%.2fs session=%s",
                step_count, action_desc[:200], current_url, duration, self.session_id,
            )
            if thinking:
                logger.debug("browser step=%d thinking=%r", step_count, thinking[:600])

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
                logger.info("run_agent: session=%s task=%r max_steps=%d", self.session_id, task[:300], s.browser.max_steps)
                history = await agent.run(max_steps=s.browser.max_steps, on_step_end=on_step_end)
                result = history.final_result() if history else "Browser task completed"
                logger.info("run_agent: session=%s completed, result_len=%d result=%r",
                            self.session_id, len(result or ""), (result or "")[:400])
                await event_queue.put(BrowserDone(result=result or "Browser task completed"))
            except Exception as e:
                logger.exception("run_agent: session=%s failed: %s", self.session_id, e)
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
    # Also check if port is already in use by another process
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(f"http://127.0.0.1:{port}/json/version", timeout=1.0)
            if resp.status_code == 200:
                # Port already in use — skip
                port += 1
    except Exception:
        pass  # Port is free
    chrome_bin = await _find_chrome_binary()
    logger.info("Starting Chrome: %s on port %d (headless=%s)", chrome_bin, port, headless)

    # Per-port profile dirs so concurrent Chrome instances don't collide on
    # SingletonLock. They still share the parent CHROME_PROFILE_DIR so it's
    # easy to wipe state for all of them at once if needed.
    profile_root = CHROME_PROFILE_DIR / f"port-{port}"
    profile_root.mkdir(parents=True, exist_ok=True)
    profile_path = str(profile_root.resolve())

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
        stderr=asyncio.subprocess.PIPE,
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
        if proc.returncode is not None:
            # Chrome exited before responding — surface its stderr instead of
            # waiting the full 15s and then masking the real cause with a
            # ProcessLookupError from kill().
            try:
                err = (await proc.stderr.read()).decode(errors="replace") if proc.stderr else ""
            except Exception:
                err = ""
            tail = err.strip().splitlines()[-5:]
            raise RuntimeError(
                f"Chrome exited (returncode={proc.returncode}) before opening "
                f"the CDP port {port}. Last stderr lines:\n  " + "\n  ".join(tail)
            )

    try:
        proc.kill()
    except ProcessLookupError:
        pass
    raise RuntimeError(f"Chrome failed to open CDP port {port} within 15 seconds")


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
    """Legacy one-shot wrapper: create a PersistentBrowser, run one agent, close.

    New code should use `PersistentBrowser.create()` + `run_agent()` directly so
    Chrome can be reused across multiple agent runs.
    """
    pb: PersistentBrowser | None = None
    frame_forwarder: asyncio.Task | None = None
    event_queue: asyncio.Queue = asyncio.Queue()

    try:
        pb = await PersistentBrowser.create(session_id=f"legacy-{uuid.uuid4().hex[:8]}")
        assert pb.stream is not None
        yield BrowserStreamReady(cdp_page_url=pb.page_ws_url, stream=pb.stream)

        # Bridge frames from pb.frame_queue → this generator's event_queue
        async def _bridge_frames():
            while True:
                frame = await pb.frame_queue.get()  # type: ignore[union-attr]
                if frame is None:
                    break
                await event_queue.put(BrowserLiveFrame(data=frame.data, timestamp=frame.timestamp))

        frame_forwarder = asyncio.create_task(_bridge_frames())

        # Bridge agent events
        async def _run_and_forward():
            async for event in pb.run_agent(task):
                await event_queue.put(event)
            await event_queue.put(None)  # sentinel

        agent_task = asyncio.create_task(_run_and_forward())

        while True:
            event = await event_queue.get()
            if event is None:
                break
            yield event
        await agent_task

    finally:
        if frame_forwarder:
            frame_forwarder.cancel()
        if pb:
            await pb.close()
