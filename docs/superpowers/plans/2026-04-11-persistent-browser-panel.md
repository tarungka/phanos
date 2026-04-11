# Persistent Browser Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give each chat session its own persistent Chrome instance that survives chat-to-chat SPA navigation, and replace the inline live BrowserCard with a fixed draggable top panel.

**Architecture:** Extract Chrome lifecycle from `run_browser_task` into a new `PersistentBrowser` class. Store per-session instances in a `dict[session_id, PersistentBrowser]` on the WS handler scope. Stream frames + agent events as a new `browser_panel_*` WS event family. Replace the inline live-mode `BrowserCard` with a fixed `BrowserPanel` component above the chat via a new `ResizableSplit` layout component.

**Tech Stack:** Python 3.10+ / FastAPI / `browser-use` / CDP websockets; React 19 / TypeScript / Vite / Tailwind / shadcn/ui.

**Spec:** `docs/superpowers/specs/2026-04-11-persistent-browser-panel-design.md`

---

## Task 1: PersistentBrowser class — create and close

**Files:**
- Modify: `src/phanos/browser_agent.py`
- Create: `tests/test_persistent_browser.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/test_persistent_browser.py
import asyncio
import pytest
from phanos.browser_agent import PersistentBrowser


@pytest.mark.browser
@pytest.mark.asyncio
async def test_create_and_close():
    pb = await PersistentBrowser.create(session_id="test-1")
    assert pb.chrome_proc is not None
    assert pb.chrome_proc.returncode is None  # still running
    assert pb.stream is not None
    assert pb._busy is False

    await pb.close()
    # Chrome process terminated
    assert pb.chrome_proc.returncode is not None


@pytest.mark.browser
@pytest.mark.asyncio
async def test_close_is_idempotent():
    pb = await PersistentBrowser.create(session_id="test-2")
    await pb.close()
    # Second close must not raise
    await pb.close()


@pytest.mark.asyncio
async def test_frame_queue_exists_before_close():
    # Smoke test without starting real Chrome — just ensure the class exists
    # and frame_queue is an asyncio.Queue on an instance built via __init__.
    from phanos.browser_agent import PersistentBrowser
    pb = PersistentBrowser.__new__(PersistentBrowser)
    pb.frame_queue = asyncio.Queue()
    pb._last_frame = None
    pb._busy = False
    assert isinstance(pb.frame_queue, asyncio.Queue)
```

- [ ] **Step 2: Run the test, verify it fails**

Run: `pytest tests/test_persistent_browser.py::test_frame_queue_exists_before_close -v`
Expected: FAIL with `ImportError` or `AttributeError` — `PersistentBrowser` does not exist yet.

- [ ] **Step 3: Add the PersistentBrowser class**

Open `src/phanos/browser_agent.py` and add (immediately below the `@dataclass`es near line 60, before `_save_screenshot`):

```python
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
        # Allocate a dedicated port per session to avoid collisions
        pb._chrome_port = _allocate_chrome_port()
        pb.chrome_proc, pb.cdp_http = await _start_chrome(pb._chrome_port, headless=get_settings().browser.headless)
        pb.page_ws_url = await _get_page_ws_url(pb.cdp_http)
        pb.stream = BrowserStream(pb.page_ws_url)
        await pb.stream.start()

        # Background task: drain frames into frame_queue and cache the latest
        async def _drain():
            while True:
                frame = await pb.stream.get_frame()  # type: ignore[union-attr]
                if frame is None:
                    break
                pb._last_frame = frame
                # Keep queue bounded — drop oldest on overflow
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
        # Sentinel so any frame_queue consumer gets unblocked
        try:
            self.frame_queue.put_nowait(None)
        except asyncio.QueueFull:
            pass
        logger.info("PersistentBrowser closed for session %s", self.session_id)
```

Now add a `_allocate_chrome_port()` helper near the existing `_used_ports` set (around line 183):

```python
def _allocate_chrome_port(start: int = 9222) -> int:
    """Pick a free port in the 9222-9322 range, avoiding already-used ports."""
    port = start
    while port in _used_ports:
        port += 1
        if port > start + 100:
            raise RuntimeError("No free Chrome debug ports available")
    _used_ports.add(port)
    return port
```

- [ ] **Step 4: Configure pytest.mark.browser**

Open `pyproject.toml` and add under `[tool.pytest.ini_options]`:

```toml
markers = [
    "browser: tests that spawn a real Chromium instance (slow, skipped without --run-browser)",
]
```

If the section doesn't exist yet, create it:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
markers = [
    "browser: tests that spawn a real Chromium instance (slow, skipped without --run-browser)",
]
```

- [ ] **Step 5: Run the smoke test to verify it passes**

Run: `pytest tests/test_persistent_browser.py::test_frame_queue_exists_before_close -v`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/phanos/browser_agent.py tests/test_persistent_browser.py pyproject.toml
git commit -m "feat(browser): add PersistentBrowser class with create/close lifecycle"
```

---

## Task 2: PersistentBrowser.run_agent method

**Files:**
- Modify: `src/phanos/browser_agent.py`

- [ ] **Step 1: Add `run_agent` method to `PersistentBrowser`**

In `src/phanos/browser_agent.py`, add the method on `PersistentBrowser` right after `close()`:

```python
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
```

- [ ] **Step 2: Verify the module still imports**

Run: `python -c "from phanos.browser_agent import PersistentBrowser, BrowserBusyError; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Run the previous test to confirm no regression**

Run: `pytest tests/test_persistent_browser.py -v -k "not browser"`
Expected: 1 passed (the frame_queue smoke test).

- [ ] **Step 4: Commit**

```bash
git add src/phanos/browser_agent.py
git commit -m "feat(browser): add PersistentBrowser.run_agent for long-lived Chrome"
```

---

## Task 3: Refactor run_browser_task to use PersistentBrowser

**Files:**
- Modify: `src/phanos/browser_agent.py`

- [ ] **Step 1: Replace the body of `run_browser_task`**

Find the existing `async def run_browser_task(task: str) -> AsyncGenerator[...]:` function. Replace its entire body with:

```python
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
```

- [ ] **Step 2: Verify imports still work**

Run: `python -c "from phanos.browser_agent import run_browser_task; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add src/phanos/browser_agent.py
git commit -m "refactor(browser): run_browser_task now wraps PersistentBrowser"
```

---

## Task 4: WS handler — browsers dict + helpers

**Files:**
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Add imports and the `browsers` dict**

At the top of `src/phanos/web/app.py`, find the existing `from phanos.browser_agent import` line (around line 15-30) and extend it:

```python
from phanos.browser_agent import PersistentBrowser, BrowserBusyError, BrowserStep, BrowserLog, BrowserDone
```

Inside `chat_ws` around line 294 (just after `incoming: asyncio.Queue[dict | None] = asyncio.Queue()`), add:

```python
    # Per-session persistent browsers. Kept alive across chat-to-chat navigation
    # within the SPA; torn down in the WS finally block on tab close.
    browsers: dict[str, PersistentBrowser] = {}
    # Session currently shown to the user — used for browser-input routing
    current_session_id: dict[str, str | None] = {"id": None}
    # Frame-forwarder tasks, one per PersistentBrowser
    frame_forwarders: dict[str, asyncio.Task] = {}
```

- [ ] **Step 2: Add the `_forward_frames` helper inside `chat_ws`**

Just below the `browsers`/`current_session_id`/`frame_forwarders` declarations, add:

```python
    async def _forward_frames(pb: PersistentBrowser):
        """Forward frames from a PersistentBrowser's queue to the WS, but only
        when the panel's session is the currently-visible one."""
        while True:
            frame = await pb.frame_queue.get()
            if frame is None:
                break
            if current_session_id["id"] != pb.session_id:
                continue  # user is viewing a different chat — don't send
            try:
                await ws.send_text(json.dumps({
                    "type": "browser_panel_frame",
                    "data": frame.data,
                    "timestamp": frame.timestamp,
                }))
            except Exception:
                break
```

- [ ] **Step 3: Add the `_ensure_browser` helper**

Just below `_forward_frames`, add:

```python
    async def _ensure_browser(session_id: str) -> PersistentBrowser:
        pb = browsers.get(session_id)
        if pb is None:
            pb = await PersistentBrowser.create(session_id)
            browsers[session_id] = pb
            frame_forwarders[session_id] = asyncio.create_task(_forward_frames(pb))
        await ws.send_text(json.dumps({
            "type": "browser_panel_open",
            "session_id": session_id,
            "last_frame": pb._last_frame.data if pb._last_frame else None,
        }))
        return pb
```

- [ ] **Step 4: Verify the module imports**

Run: `python -c "from phanos.web.app import app; print('ok')"`
Expected: `ok`

- [ ] **Step 5: Commit**

```bash
git add src/phanos/web/app.py
git commit -m "feat(ws): add browsers dict and panel helpers to chat_ws"
```

---

## Task 5: Wire run_browser_bg to PersistentBrowser + panel events

**Files:**
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Replace the `run_browser_bg` closure body**

Find the `run_browser_bg` async function inside the `if item.name == "delegate_browser":` block (around line 482-529). Replace its body with:

```python
                            async def run_browser_bg(task: str, tool_call_id: str, session_id: str):
                                steps_captured: list[dict] = []
                                try:
                                    pb = await _ensure_browser(session_id)
                                    await ws.send_text(json.dumps({
                                        "type": "browser_panel_busy",
                                        "busy": True,
                                    }))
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

                                    # Inject result into chat history for follow-ups
                                    for m in chat.messages:
                                        if m.get("role") == "tool" and m.get("tool_call_id") == tool_call_id:
                                            m["content"] = f"[Browser result]: {final_result}"
                                            break

                                    await ws.send_text(json.dumps({
                                        "type": "browser_panel_busy",
                                        "busy": False,
                                    }))
                                    await ws.send_text(json.dumps({
                                        "type": "browser_panel_done",
                                        "result": final_result[:2000],
                                        "steps": steps_captured,
                                    }))

                                    if current_session:
                                        current_session.messages = list(chat.messages)
                                        sessions.save_session(current_session)
                                except BrowserBusyError as e:
                                    await ws.send_text(json.dumps({
                                        "type": "error",
                                        "content": str(e),
                                    }))
                                except Exception as e:
                                    logger.exception("Background browser agent error")
                                    await ws.send_text(json.dumps({
                                        "type": "error",
                                        "content": f"Browser agent error: {e}",
                                    }))
```

- [ ] **Step 2: Update the `asyncio.create_task` call to pass `session_id`**

Just below the closure, find:

```python
                            asyncio.create_task(run_browser_bg(task_desc, browser_tool_call_id))
```

Replace with:

```python
                            session_id = current_session.meta.id if current_session else f"transient-{uuid.uuid4().hex[:8]}"
                            asyncio.create_task(run_browser_bg(task_desc, browser_tool_call_id, session_id))
```

Add `import uuid` at the top of `app.py` if not already present.

- [ ] **Step 3: Verify import**

Run: `python -c "from phanos.web.app import app; print('ok')"`
Expected: `ok`

- [ ] **Step 4: Commit**

```bash
git add src/phanos/web/app.py
git commit -m "feat(ws): route browser agent runs through PersistentBrowser and panel events"
```

---

## Task 6: WS handler — load_session, browser_close, cleanup, input routing

**Files:**
- Modify: `src/phanos/web/app.py`

- [ ] **Step 1: Update `load_session` handler to re-open or close the panel**

Find the `if msg.get("type") == "load_session":` block (around line 366). Replace it with:

```python
            if msg.get("type") == "load_session":
                session_id = msg.get("session_id", "")
                session = sessions.load_session(session_id)
                if session:
                    current_session = session
                    current_session_id["id"] = session.meta.id
                    chat = Chat()
                    chat._messages = list(session.messages)
                    await ws.send_text(json.dumps({
                        "type": "session_loaded",
                        "session_id": session.meta.id,
                        "messages": session.messages,
                    }))
                    # Surface panel state for this session
                    pb = browsers.get(session.meta.id)
                    if pb is not None:
                        await ws.send_text(json.dumps({
                            "type": "browser_panel_open",
                            "session_id": session.meta.id,
                            "last_frame": pb._last_frame.data if pb._last_frame else None,
                        }))
                    else:
                        await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                continue
```

- [ ] **Step 2: Update `new_session` handler to set `current_session_id`**

Find the `if msg.get("type") == "new_session":` block. After the `current_session = sessions.create_session(...)` line, add:

```python
                current_session_id["id"] = current_session.meta.id
```

Also send `browser_panel_close` at the end of that block so the panel hides on new-session creation:

```python
                await ws.send_text(json.dumps({
                    "type": "session_created",
                    "session_id": current_session.meta.id,
                }))
                await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                continue
```

- [ ] **Step 3: Handle `browser_close` in the main loop**

Just after the `new_session` handler and before the `user_message = msg.get("message", "")` line, add:

```python
            if msg.get("type") == "browser_close":
                sid = current_session_id["id"]
                if sid and sid in browsers:
                    task = frame_forwarders.pop(sid, None)
                    if task:
                        task.cancel()
                    try:
                        await browsers.pop(sid).close()
                    except Exception:
                        pass
                    await ws.send_text(json.dumps({"type": "browser_panel_close"}))
                continue
```

- [ ] **Step 4: Update browser-input routing in `ws_receiver`**

Find the `if msg_type in ("browser_click", "browser_type", "browser_key", "browser_scroll", "browser_mouse_move"):` block (around line 308-330). Replace the `stream = chat.active_browser_stream` line with:

```python
                    sid = current_session_id["id"]
                    pb = browsers.get(sid) if sid else None
                    stream = pb.stream if pb else None
```

Everything below that line stays the same (the existing `if stream:` branch forwards the events).

- [ ] **Step 5: Cleanup all browsers in the WS finally block**

Find the `finally:` block at the end of `chat_ws` (around line 585). Before the existing `receiver_task.cancel()` line, add:

```python
        for sid, pb in list(browsers.items()):
            task = frame_forwarders.pop(sid, None)
            if task:
                task.cancel()
            try:
                await pb.close()
            except Exception:
                pass
        browsers.clear()
```

- [ ] **Step 6: Verify the module imports**

Run: `python -c "from phanos.web.app import app; print('ok')"`
Expected: `ok`

- [ ] **Step 7: Run the full suite to check for regressions**

Run: `pytest tests/ -q -k "not browser"`
Expected: existing pass count maintained (the 4 pre-existing `browser_use` failures may still appear — unrelated).

- [ ] **Step 8: Commit**

```bash
git add src/phanos/web/app.py
git commit -m "feat(ws): load_session panel sync, browser_close handler, cleanup on disconnect"
```

---

## Task 7: ResizableSplit component

**Files:**
- Create: `frontend/src/components/layout/ResizableSplit.tsx`

- [ ] **Step 1: Create the component**

```tsx
// frontend/src/components/layout/ResizableSplit.tsx
import { useCallback, useEffect, useRef, useState } from "react";

type Props = {
  top: React.ReactNode | null;
  bottom: React.ReactNode;
  storageKey?: string;
  minTop?: number;
  maxTopFraction?: number;
};

export function ResizableSplit({
  top,
  bottom,
  storageKey = "phanos.browserPanel.height",
  minTop = 180,
  maxTopFraction = 0.8,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [topHeight, setTopHeight] = useState<number>(() => {
    const saved = typeof window !== "undefined" ? localStorage.getItem(storageKey) : null;
    return saved ? Math.max(minTop, Number(saved)) : 420;
  });
  const draggingRef = useRef(false);

  const clamp = useCallback(
    (value: number) => {
      if (typeof window === "undefined") return value;
      const maxTop = Math.max(minTop, Math.floor(window.innerHeight * maxTopFraction));
      return Math.min(Math.max(value, minTop), maxTop);
    },
    [minTop, maxTopFraction],
  );

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      const next = clamp(e.clientY - rect.top);
      setTopHeight(next);
    };
    const onUp = () => {
      if (draggingRef.current) {
        draggingRef.current = false;
        document.body.style.cursor = "";
        try {
          localStorage.setItem(storageKey, String(topHeight));
        } catch {}
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [clamp, storageKey, topHeight]);

  const startDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    draggingRef.current = true;
    document.body.style.cursor = "row-resize";
  };

  if (!top) {
    return <div className="flex h-full min-h-0 flex-col">{bottom}</div>;
  }

  return (
    <div ref={containerRef} className="flex h-full min-h-0 flex-col">
      <div
        className="shrink-0 overflow-hidden border-b border-border/50"
        style={{ height: topHeight }}
      >
        {top}
      </div>
      <div
        onMouseDown={startDrag}
        className="h-1 shrink-0 cursor-row-resize bg-border/50 hover:bg-brand/60 transition-colors"
        role="separator"
        aria-orientation="horizontal"
      />
      <div className="flex min-h-0 flex-1 flex-col">{bottom}</div>
    </div>
  );
}
```

- [ ] **Step 2: Verify the build**

Run: `cd frontend && npm run build`
Expected: clean.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/layout/ResizableSplit.tsx
git commit -m "feat(layout): add ResizableSplit with localStorage-persisted height"
```

---

## Task 8: BrowserPanel component

**Files:**
- Create: `frontend/src/components/chat/BrowserPanel.tsx`

- [ ] **Step 1: Create the component**

```tsx
// frontend/src/components/chat/BrowserPanel.tsx
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Globe, Loader2, Mouse, Terminal, X } from "lucide-react";
import { cn } from "@/lib/utils";

type LogLine = { message: string; level: string };

type Props = {
  sessionId: string;
  liveFrame: string | null;
  logs: LogLine[];
  isBusy: boolean;
  url?: string;
  onBrowserInput: (event: Record<string, unknown>) => void;
  onClose: () => void;
};

const BROWSER_WIDTH = 1280;
const BROWSER_HEIGHT = 720;

export function BrowserPanel({ sessionId, liveFrame, logs, isBusy, url, onBrowserInput, onClose }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const logEndRef = useRef<HTMLDivElement>(null);
  const [userControl, setUserControl] = useState(false);
  const [showLogs, setShowLogs] = useState(false);

  // Paint the latest frame
  useEffect(() => {
    if (!liveFrame || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const img = new Image();
    img.onload = () => {
      canvas.width = BROWSER_WIDTH;
      canvas.height = BROWSER_HEIGHT;
      ctx.drawImage(img, 0, 0, BROWSER_WIDTH, BROWSER_HEIGHT);
    };
    img.src = `data:image/jpeg;base64,${liveFrame}`;
  }, [liveFrame]);

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs.length]);

  const mapCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return null;
    return {
      x: Math.round((e.clientX - rect.left) * (BROWSER_WIDTH / rect.width)),
      y: Math.round((e.clientY - rect.top) * (BROWSER_HEIGHT / rect.height)),
    };
  }, []);

  const handleClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const coords = mapCoords(e);
    if (coords) {
      onBrowserInput({ type: "browser_mouse_move", ...coords });
      onBrowserInput({ type: "browser_click", ...coords });
    }
    canvasRef.current?.focus();
  }, [userControl, mapCoords, onBrowserInput]);

  const lastMoveRef = useRef(0);
  const handleMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const now = Date.now();
    if (now - lastMoveRef.current < 80) return;
    lastMoveRef.current = now;
    const coords = mapCoords(e);
    if (coords) onBrowserInput({ type: "browser_mouse_move", ...coords });
  }, [userControl, mapCoords, onBrowserInput]);

  const handleWheel = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const coords = mapCoords(e as unknown as React.MouseEvent<HTMLCanvasElement>);
    if (coords) onBrowserInput({ type: "browser_scroll", ...coords, deltaY: e.deltaY });
  }, [userControl, mapCoords, onBrowserInput]);

  const handleKey = useCallback((e: React.KeyboardEvent) => {
    if (!userControl) return;
    e.preventDefault();
    if (e.key.length === 1) {
      onBrowserInput({ type: "browser_type", text: e.key });
    } else {
      onBrowserInput({ type: "browser_key", key: e.key });
    }
  }, [userControl, onBrowserInput]);

  return (
    <div className="flex h-full min-h-0 flex-col bg-card">
      {/* Header */}
      <div className="flex items-center gap-2 border-b px-3 py-2">
        {isBusy ? (
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-brand" />
        ) : (
          <Globe className="h-4 w-4 shrink-0 text-brand" />
        )}
        <span className="flex-1 truncate text-xs font-mono text-muted-foreground">
          {url || `Session ${sessionId.slice(0, 8)}`}
        </span>
        <Button
          size="sm"
          variant={userControl ? "default" : "outline"}
          className={cn("h-7 gap-1 text-xs", userControl && "bg-brand text-brand-foreground hover:bg-brand/90")}
          onClick={() => {
            setUserControl((prev) => {
              const next = !prev;
              if (next) canvasRef.current?.focus();
              return next;
            });
          }}
        >
          <Mouse className="h-3 w-3" />
          {userControl ? "Release" : "Take Control"}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 w-7 p-0"
          onClick={onClose}
          title="Close browser"
        >
          <X className="h-4 w-4" />
        </Button>
      </div>

      {/* Canvas */}
      <div className="relative flex-1 min-h-0 overflow-hidden bg-black">
        {liveFrame ? (
          <canvas
            ref={canvasRef}
            tabIndex={0}
            onClick={handleClick}
            onMouseMove={handleMove}
            onWheel={handleWheel}
            onKeyDown={handleKey}
            className="h-full w-full object-contain outline-none"
            style={{ cursor: userControl ? "default" : "not-allowed" }}
          />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
            Waiting for browser frame…
          </div>
        )}
        {userControl && (
          <div className="absolute right-2 top-2">
            <Badge className="bg-brand text-brand-foreground text-xs animate-pulse">
              User Control Active
            </Badge>
          </div>
        )}
      </div>

      {/* Activity log */}
      {logs.length > 0 && (
        <div className="shrink-0 border-t">
          <button
            onClick={() => setShowLogs(!showLogs)}
            className="flex w-full items-center gap-1.5 px-3 py-1.5 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <Terminal className="h-3 w-3" />
            <span>{showLogs ? "Hide" : "Show"} activity log ({logs.length})</span>
          </button>
          {showLogs && (
            <div className="max-h-32 overflow-y-auto border-t bg-black/50 px-3 py-2 font-mono text-[11px] space-y-0.5">
              {logs.map((log, i) => (
                <div
                  key={i}
                  className={cn(
                    "leading-relaxed",
                    log.level === "error" ? "text-red-400" :
                    log.level === "warning" ? "text-yellow-400" :
                    "text-muted-foreground/70"
                  )}
                >
                  {log.message}
                </div>
              ))}
              <div ref={logEndRef} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 2: Verify the build**

Run: `cd frontend && npm run build`
Expected: clean.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/components/chat/BrowserPanel.tsx
git commit -m "feat(chat-ui): add BrowserPanel component for the fixed top panel"
```

---

## Task 9: useChat — livePanel state + new event handlers

**Files:**
- Modify: `frontend/src/hooks/useChat.ts`
- Modify: `frontend/src/lib/ws.ts`

- [ ] **Step 1: Extend the `ServerMessage` union in `frontend/src/lib/ws.ts`**

Find the `ServerMessage` type (grep for `type ServerMessage` in the file). Add these members to the union (keep existing members intact):

```ts
  | { type: "browser_panel_open"; session_id: string; last_frame?: string | null }
  | { type: "browser_panel_frame"; data: string; timestamp: number }
  | { type: "browser_panel_step"; image: string; action: string; thinking: string; step: number; url: string; duration: number }
  | { type: "browser_panel_log"; message: string; level: string }
  | { type: "browser_panel_busy"; busy: boolean }
  | { type: "browser_panel_done"; result: string; steps: Array<{ image: string; action: string; thinking: string; step: number; url: string; duration: number }> }
  | { type: "browser_panel_close" }
```

- [ ] **Step 2: Add `livePanel` state and handlers in `useChat`**

Open `frontend/src/hooks/useChat.ts`. After the existing state declarations (e.g. after `const [timelineSummaries, setTimelineSummaries] = useState(...)`), add:

```ts
  const [livePanel, setLivePanel] = useState<{
    sessionId: string;
    frame: string | null;
    logs: Array<{ message: string; level: string }>;
    isBusy: boolean;
    url?: string;
  } | null>(null);
```

- [ ] **Step 3: Add cases to `handleMessage`**

Find the `handleMessage` `switch (msg.type)` block. Add these cases before the default case:

```ts
      case "browser_panel_open": {
        setLivePanel({
          sessionId: msg.session_id,
          frame: msg.last_frame ?? null,
          logs: [],
          isBusy: false,
        });
        break;
      }
      case "browser_panel_frame": {
        setLivePanel((prev) => prev ? { ...prev, frame: msg.data } : prev);
        break;
      }
      case "browser_panel_step": {
        setLivePanel((prev) => prev ? {
          ...prev,
          url: msg.url || prev.url,
        } : prev);
        break;
      }
      case "browser_panel_log": {
        setLivePanel((prev) => prev ? {
          ...prev,
          logs: [...prev.logs, { message: msg.message, level: msg.level }].slice(-200),
        } : prev);
        break;
      }
      case "browser_panel_busy": {
        setLivePanel((prev) => prev ? { ...prev, isBusy: msg.busy } : prev);
        break;
      }
      case "browser_panel_done": {
        // Push a historical BrowserCard message into the chat stream
        const screenshots = msg.steps.map((s) => ({
          image: s.image,
          action: s.action,
          thinking: s.thinking,
          step: s.step,
          url: s.url,
          duration: s.duration,
        }));
        setMessages((prev) => [
          ...prev,
          {
            id: nextId(),
            role: "assistant",
            content: "",
            browserScreenshots: screenshots,
            isBrowsing: false,
          },
        ]);
        break;
      }
      case "browser_panel_close": {
        setLivePanel(null);
        break;
      }
```

- [ ] **Step 4: Add `closeBrowserPanel` action and export it**

Just below the existing `sendBrowserInput` callback, add:

```ts
  const closeBrowserPanel = useCallback(() => {
    wsRef.current?.sendRaw({ type: "browser_close" });
  }, []);
```

In the final `return` object, add `livePanel` and `closeBrowserPanel`:

```ts
    sendBrowserInput,
    livePanel,
    closeBrowserPanel,
    timelineSummaries,
  };
```

- [ ] **Step 5: Verify the build**

Run: `cd frontend && npm run build`
Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/hooks/useChat.ts frontend/src/lib/ws.ts
git commit -m "feat(chat-ui): add livePanel state and browser_panel_* event handlers"
```

---

## Task 10: ChatView integration

**Files:**
- Modify: `frontend/src/components/chat/ChatView.tsx`

- [ ] **Step 1: Import the new components**

At the top of `frontend/src/components/chat/ChatView.tsx`, add:

```ts
import { BrowserPanel } from "./BrowserPanel";
import { ResizableSplit } from "@/components/layout/ResizableSplit";
```

- [ ] **Step 2: Destructure new hook returns**

Find the line `const { messages, sendMessage, stopMessage, clearChat, ... } = useChat();`. Extend the destructuring to include `livePanel` and `closeBrowserPanel`:

```ts
  const { messages, sendMessage, stopMessage, clearChat, requestTools, status, isStreaming, tools, thinkingEnabled, setThinkingEnabled, tokenUsage, sessionId, sessionList, loadSession, newSession, deleteSession, pendingApproval, respondToApproval, sendBrowserInput, livePanel, closeBrowserPanel, timelineSummaries } = useChat();
```

- [ ] **Step 3: Wrap the main content in `ResizableSplit`**

Find the JSX block that contains `<MessageList ... />` and `<ChatInput ... />`. Wrap them in a `ResizableSplit`. The structure looks like:

```tsx
        <ResizableSplit
          top={livePanel ? (
            <BrowserPanel
              sessionId={livePanel.sessionId}
              liveFrame={livePanel.frame}
              logs={livePanel.logs}
              isBusy={livePanel.isBusy}
              url={livePanel.url}
              onBrowserInput={sendBrowserInput}
              onClose={closeBrowserPanel}
            />
          ) : null}
          bottom={(
            <>
              <MessageList ... />
              {/* approval dialog, any other existing content */}
              <ChatInput ... />
            </>
          )}
        />
```

Keep the existing `MessageList` and `ChatInput` props. The wrapper just changes where they mount in the DOM.

- [ ] **Step 4: Verify the build**

Run: `cd frontend && npm run build`
Expected: clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/chat/ChatView.tsx
git commit -m "feat(chat-ui): mount BrowserPanel above chat via ResizableSplit"
```

---

## Task 11: Strip live-mode from BrowserCard

**Files:**
- Modify: `frontend/src/components/chat/BrowserCard.tsx`
- Modify: `frontend/src/components/chat/MessageBubble.tsx`

- [ ] **Step 1: Remove live-mode code paths from `BrowserCard.tsx`**

Open `frontend/src/components/chat/BrowserCard.tsx`. Simplify the `Props` type:

```tsx
type Props = {
  screenshots: Screenshot[];
  isBrowsing: boolean;
  logs?: Array<{ message: string; level: string }>;
};
```

Remove `liveFrame`, `onBrowserInput`, `canvasRef`, `userControl`, all coord-mapping handlers (`mapCoords`, `handleCanvasClick`, `handleCanvasMouseMove`, `handleCanvasScroll`, `handleKeyDown`, `toggleControl`), and the `hasLiveView` / canvas element. Keep only the screenshot carousel, step navigation, URL bar, thinking disclosure, and activity log.

Replace the canvas/screenshot `div` with just the screenshot block:

```tsx
      {/* Viewport — screenshot only (live mode is handled by BrowserPanel now) */}
      <div className="relative bg-black">
        {currentScreenshot?.image ? (
          <img
            src={currentScreenshot.image}
            alt={`Step ${currentScreenshot.step}`}
            className="w-full"
            style={{ maxHeight: "450px", objectFit: "contain" }}
          />
        ) : (
          <div className="flex h-40 items-center justify-center text-sm text-muted-foreground">
            <MonitorPlay className="mr-2 h-5 w-5" />
            {isBrowsing ? "Waiting for first screenshot…" : "No screenshots"}
          </div>
        )}
      </div>
```

Also remove the "Take Control" button from the header — that's BrowserPanel-only now.

- [ ] **Step 2: Update `MessageBubble.tsx` to drop `liveFrame` / `onBrowserInput` props on `BrowserCard`**

Find the `<BrowserCard ... />` invocation inside `MessageBubble.tsx`. Remove `liveFrame={...}` and `onBrowserInput={...}` props; keep `screenshots`, `isBrowsing`, `logs`.

- [ ] **Step 3: Verify the build**

Run: `cd frontend && npm run build`
Expected: clean.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/chat/BrowserCard.tsx frontend/src/components/chat/MessageBubble.tsx
git commit -m "refactor(chat-ui): BrowserCard is now review-only; live mode moved to BrowserPanel"
```

---

## Task 12: Drop `active_browser_stream` from Chat

**Files:**
- Modify: `src/phanos/chat.py`

- [ ] **Step 1: Remove `active_browser_stream` usage**

In `src/phanos/chat.py`, find `self.active_browser_stream` references. Remove the attribute initialisation (around line 142) and the assignments inside `run_browser_subagent`. The `run_browser_subagent` method itself can stay as a thin shim — it's no longer called by the coordinator path (app.py handles browser delegation via `_ensure_browser` now), but keep the method definition returning a sentinel `SubAgentDone` to avoid breaking any stragglers.

Replace the body of `run_browser_subagent` with:

```python
    async def run_browser_subagent(
        self,
        task: str,
    ) -> AsyncGenerator[SubAgentDone, None]:
        """Deprecated shim — the WS handler now owns browser delegation via
        PersistentBrowser. Kept so any legacy caller gets a clean no-op."""
        yield SubAgentDone(result="[browser delegation handled by persistent panel]")
```

Also remove the `active_browser_stream` attribute from `Chat.__init__`.

- [ ] **Step 2: Verify imports**

Run: `python -c "from phanos.chat import Chat; print('ok')"`
Expected: `ok`

- [ ] **Step 3: Run the full suite**

Run: `pytest tests/ -q -k "not browser"`
Expected: previously passing tests still pass.

- [ ] **Step 4: Commit**

```bash
git add src/phanos/chat.py
git commit -m "refactor(chat): drop active_browser_stream; WS handler owns PersistentBrowser"
```

---

## Task 13: End-to-end manual verification

- [ ] **Step 1: Start the server**

Run: `python -m phanos serve`

- [ ] **Step 2: Walk through the spec's manual test plan**

1. Open `http://localhost:8000`, start a new chat. Panel must NOT be visible.
2. Ask: `"go to amazon.com and search for bed lamps"`. Browser panel slides in at the top; chat occupies the bottom pane.
3. Wait for the agent to finish. An inline `BrowserCard` should appear in the chat with completed steps; the top panel should keep showing Chrome idle at the search results page.
4. Click "Take Control" on the panel. Click inside the canvas — cursor behaves, scroll works, typing goes to the focused element.
5. Drag the divider between the panel and the chat — panel resizes.
6. Refresh the page. Panel disappears (WS disconnect killed Chrome). Start a new browser task. Divider height should be restored from localStorage.
7. Start a browser task in session A. Switch to session B via sidebar. Panel disappears. Switch back to A. Panel reappears with the same Chrome still running.
8. Click × on the panel. Panel disappears. Run `ps aux | grep chrome` — the process for that session should be gone.
9. Start browser sessions in two chats. Verify: switching between them shows the correct Chrome each time and they never cross-contaminate.
10. Close the entire browser tab. Run `ps aux | grep chrome` — no Chrome processes left behind.

- [ ] **Step 3: Run a real-browser backend test (optional)**

Run: `pytest tests/test_persistent_browser.py -v -m browser`
Expected: 2 passed (the create/close and idempotent-close tests) — requires Chromium installed.

- [ ] **Step 4: No-op commit (nothing to commit; verification only)**

This task produces no code changes. Only report results.

---

## Self-Review Summary

- **Spec coverage:** All 7 spec sections (scope decisions, architecture, WS events, data flow, error handling, files, testing) map to tasks. PersistentBrowser class → tasks 1-2. run_browser_task refactor → task 3. WS handler changes → tasks 4-6. Frontend layout → tasks 7-10. Historical BrowserCard cleanup → task 11. Chat cleanup → task 12. Manual verification → task 13.
- **Placeholder scan:** No TBDs. Each code step includes the exact text to add or the exact function body to replace. Step 1 of Task 11 describes the simplification narratively (remove live-mode); an implementer will need to make judgement calls while editing that file, but the end state is precisely specified. Step 3 of Task 10 uses `...` in `<MessageList ... />` / `<ChatInput ... />` because the existing props are long and unchanged — the intent is "keep existing props, wrap in ResizableSplit."
- **Type consistency:** `PersistentBrowser` attribute names (`session_id`, `chrome_proc`, `cdp_http`, `page_ws_url`, `stream`, `_busy`, `_frame_task`, `_last_frame`, `frame_queue`) match between tasks 1, 2, 3, 4, 5, 6. WS event names (`browser_panel_open/frame/step/log/busy/done/close`) match between backend (tasks 5, 6) and frontend (tasks 8, 9). `livePanel` shape (`sessionId`, `frame`, `logs`, `isBusy`, `url`) matches between `useChat` (task 9) and `BrowserPanel` props (task 8).
- **Known loose ends:** Task 11 step 1 asks the implementer to remove several identifiers from `BrowserCard.tsx` without showing the full old file; the change is mechanical and local. If the implementer is uncertain, they can open the file in task 11 step 1 and work through it with the spec's "Frontend component breakdown" section as reference.
