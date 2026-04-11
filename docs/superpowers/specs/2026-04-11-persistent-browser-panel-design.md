# Persistent Browser Panel — Design Spec

**Date:** 2026-04-11
**Status:** Approved

## Goal

Give each chat session its own persistent Chrome instance that stays alive for the lifetime of the WebSocket, and a fixed draggable browser panel at the top of the chat view that shows the live stream, forwards clicks/keys, and survives chat-to-chat navigation within the SPA.

## Problem

Today `run_browser_task` in `src/phanos/browser_agent.py` is an async generator whose `try:` block spawns Chrome and whose `finally:` block kills it. The instant the browser-use agent completes, Chrome dies and `chat.active_browser_stream` is cleared. The live browser view is rendered inline inside the chat message via `BrowserCard` in `frontend/src/components/chat/MessageBubble.tsx`.

That forces three annoyances:

1. Every browser task starts from scratch — no continuity from one task to the next within the same chat.
2. Switching to a different chat session tears down any in-progress view because `BrowserCard` lives inside a message and `active_browser_stream` is per-`Chat` instance, which gets replaced on `load_session`.
3. The user has no persistent interactive surface. If the model stops mid-task and the user wants to "finish by hand," they can only do it during the exact tool-call window.

## Scope

- **Per-session Chrome** — one persistent browser per chat session id, kept in a `dict[session_id, PersistentBrowser]` on the WS handler scope.
- **Lifecycle:** survives chat switches within the SPA (WS stays connected), dies on full tab close or refresh (WS disconnect cleanup).
- **Empty state:** panel hidden when no browser has been started; appears automatically on the first `delegate(tools=["browser"])`.
- **Historical runs:** once an agent run ends, a compact inline review-mode `BrowserCard` goes into the message stream; the top panel keeps showing the still-alive Chrome so the user can take over.
- **Layout:** horizontal draggable divider between the panel and the chat, height persisted in localStorage.

## Non-Goals

- Persisting the browser across full page reloads / tab closes.
- Multiple concurrent agents against the same Chrome (single `_busy` flag prevents it).
- Multi-window / multi-tab inside the Chrome instance. The screencast attaches to the first page; in-page navigation is fine, opening new tabs is not supported in this pass.
- Surfacing the idle "Take Control" affordance to the model itself — it stays a user-only feature.
- A "Start browser" button — empty panel stays hidden until the model delegates.

## Architecture

### Backend

A new `PersistentBrowser` class in `src/phanos/browser_agent.py` owns the long-lived Chrome + CDP screencast. The existing helpers (`_start_chrome`, `_get_page_ws_url`, `_find_chrome_binary`) stay as-is.

```python
class PersistentBrowser:
    session_id: str
    chrome_proc: asyncio.subprocess.Process
    cdp_http: str
    page_ws_url: str
    stream: BrowserStream          # owns the screencast websocket + input forwarding
    _busy: bool                    # True while an agent is running
    _frame_task: asyncio.Task      # drains stream frames into frame_queue
    _last_frame: BrowserFrame | None  # cached for replay on panel re-open
    frame_queue: asyncio.Queue[BrowserFrame | None]

    @classmethod
    async def create(cls, session_id: str) -> "PersistentBrowser":
        # start Chrome, resolve page WS URL, start BrowserStream, start _frame_task
        ...

    async def run_agent(self, task: str, llm) -> AsyncGenerator[...]:
        # sets _busy=True on entry, False in finally; runs browser-use Agent
        # against the already-live Chrome and yields BrowserStep/BrowserLog/BrowserDone
        ...

    async def close(self) -> None:
        # idempotent; cancels _frame_task, stops stream, terminates Chrome
        ...
```

`create()` moves everything that's currently inside `run_browser_task`'s try-block into the constructor. The `finally` block that used to kill Chrome is now only in `close()`.

`run_agent()` takes the browser-use plumbing (the `Agent` construction, `on_step_end` callback, log queue, step events) and runs it against already-live Chrome. Yields the same event types as today.

`run_browser_task` is kept as a thin wrapper (`create` → `run_agent` → `close` in a finally) so any legacy callers still work, but the new WS handler uses `PersistentBrowser` directly.

**Frame streaming:** `_frame_task` drains `stream.get_frame()` in an infinite loop and puts each frame into the per-session `frame_queue` that the WS handler forwards. Runs whenever `PersistentBrowser` exists — even when no agent is active — so user-interactive frames continue flowing.

### WS Handler (`src/phanos/web/app.py`)

- Add scope-level `browsers: dict[str, PersistentBrowser] = {}` inside `chat_ws`.
- New helper `_ensure_browser(session_id)` — looks up or creates a `PersistentBrowser`, starts a frame-forwarder task for it, sends `browser_panel_open`.
- New helper `_forward_frames(pb)` — background task per `PersistentBrowser` that reads from `pb.frame_queue` and sends `browser_panel_frame` WS messages.
- Replace the `run_browser_bg` closure body: instead of calling `run_browser_task`, it calls `_ensure_browser(session_id)` then `pb.run_agent(task)`. Step events go out as `browser_panel_step` + `browser_panel_log`; on completion emits `browser_panel_busy: false` then `browser_panel_done` with the final screenshot URL and result. The panel **stays open**.
- On `load_session`, check `browsers.get(session_id)`. If present, re-send `browser_panel_open` with the cached `_last_frame` so the newly-mounted panel instantly shows the current state. If absent, send `browser_panel_close`.
- New client-to-server message `{type: "browser_close"}` handler: `await browsers.pop(session_id).close()`, send `browser_panel_close`.
- On WS close (existing `finally:`), iterate `browsers.values()` and `await pb.close()` on each.
- Browser input routing (`browser_click`, `browser_mouse_move`, `browser_type`, `browser_key`, `browser_scroll`) no longer looks at `chat.active_browser_stream`. It looks up `browsers.get(current_session_id)` and forwards to that `pb.stream`.

### Chat (`src/phanos/chat.py`)

- Remove `self.active_browser_stream` (moved to the WS-handler-level dict).
- `run_browser_subagent` becomes a thin shim that yields a sentinel telling `app.py` "spawn a browser agent for this session." The WS handler takes over Chrome ownership.
- `delegate_browser` path in `Chat.send` stays the same (still yields the `ToolCall(name="delegate_browser", ...)` marker that `app.py` catches).

### New WS Event Types (server → client)

| Event                  | Payload                                                  | Purpose |
|------------------------|----------------------------------------------------------|---------|
| `browser_panel_open`   | `{session_id, url?, last_frame?}`                        | Show the panel, optionally seed with cached frame |
| `browser_panel_frame`  | `{data, timestamp}`                                      | Live frame (base64 JPEG) |
| `browser_panel_step`   | `{action, thinking, url, step, duration}`                | Agent step (for history card) |
| `browser_panel_log`    | `{message, level}`                                       | Log line for the activity log |
| `browser_panel_busy`   | `{busy: bool}`                                           | Agent started/idle — toggles panel header spinner |
| `browser_panel_done`   | `{result, screenshot_url, steps: [...]}`                 | Agent finished — used to push an inline history card |
| `browser_panel_close`  | `{}`                                                     | Tear down the panel on the frontend |

Client → server browser-input event types are unchanged.

### Frontend

**New component — `frontend/src/components/chat/BrowserPanel.tsx`:**

Derived from today's `BrowserCard` but sheds the review/history concerns.

```tsx
type Props = {
  sessionId: string;
  liveFrame: string | null;
  logs: Array<{ message: string; level: string }>;
  isBusy: boolean;
  onBrowserInput: (event: Record<string, unknown>) => void;
  onClose: () => void;
};
```

Layout: header bar (URL, busy spinner, "Take Control" toggle, × close), canvas (same coord-mapping code as `BrowserCard`), collapsible activity log. No step dots, no screenshot carousel — those live in the inline history card.

**New component — `frontend/src/components/layout/ResizableSplit.tsx`:**

Reusable horizontal splitter. Stores top-panel height in `localStorage["phanos.browserPanel.height"]`. Clamps to `[180, window.innerHeight * 0.8]`. When `top` prop is null, only renders the bottom child at full height (divider hidden) — so text-only sessions look identical to today.

**`useChat` hook updates:**

```ts
const [livePanel, setLivePanel] = useState<{
  sessionId: string;
  frame: string | null;
  logs: Array<{ message: string; level: string }>;
  isBusy: boolean;
} | null>(null);
```

- Handle new `browser_panel_*` events by updating `livePanel`.
- On `browser_panel_done`, push a historical `ChatMessage` with `browserScreenshots` populated into the message stream so the run remains scrollable through history.
- Keep existing per-message browser events for old saved sessions (backwards compatibility — the old inline cards still render from history).
- Expose `livePanel` and `closeBrowserPanel()` (sends `{type: "browser_close"}`).

**`ChatView.tsx` layout:**

```tsx
<ResizableSplit
  top={livePanel && (
    <BrowserPanel
      {...livePanel}
      onBrowserInput={sendBrowserInput}
      onClose={closeBrowserPanel}
    />
  )}
  bottom={<>
    <MessageList ... />
    <ChatInput ... />
  </>}
/>
```

**`BrowserCard.tsx` cleanup:**

Strip `liveFrame` + `onBrowserInput` code paths. Becomes a pure review component: header ("Browser session"), URL/action/thinking per step, screenshot carousel, collapsible activity log. Still rendered by `MessageBubble` when a message has `browserScreenshots`.

**`MessageBubble.tsx`:**

Remove the `liveFrame` prop threading to `BrowserCard`.

**`frontend/src/lib/ws.ts`:**

Extend `ServerMessage` union with the new event types.

## Data Flow

### First browser task in a session

1. User: "search Amazon for bed lamps"
2. Coordinator emits `delegate(task="...", tools=["browser"])`
3. `run_browser_bg` closure in WS handler fires
4. `_ensure_browser(session.id)` — no entry in dict → `await PersistentBrowser.create(session.id)` starts Chrome + screencast → stored in dict → `browser_panel_open` sent
5. Frontend `useChat` sets `livePanel` → `ChatView` mounts `BrowserPanel` via `ResizableSplit`
6. `pb.run_agent(task)` begins → emits steps/logs → WS routes them as `browser_panel_*` events; frames flow through `_forward_frames` as `browser_panel_frame`
7. Agent emits `BrowserDone` → `browser_panel_busy: false` + `browser_panel_done` with final screenshot + result
8. Frontend pushes a historical `BrowserCard` message into the chat stream; top panel keeps showing Chrome (idle, interactable)

### Session switch (away)

1. User clicks session B in sidebar → `sendRaw({type: "load_session", session_id: "B"})`
2. WS handler loads session B's messages → `browsers.get("B")` → not present → `browser_panel_close`
3. Frontend clears `livePanel` → `ResizableSplit` hides top panel → chat fills the viewport
4. Chrome for session A stays alive in the server-side dict

### Session switch (back)

1. `load_session` for A → `browsers["A"]` exists → `browser_panel_open` with cached `_last_frame`
2. Frontend re-mounts `BrowserPanel` with the seed frame
3. The frame streamer keeps emitting fresh frames so the view catches up to live state

### Tab close

1. WS disconnect → `finally:` block in `chat_ws` → `for pb in browsers.values(): await pb.close()` → each Chrome terminated → streams torn down

### Manual close

1. User clicks × on `BrowserPanel` → `closeBrowserPanel()` sends `{type: "browser_close"}`
2. WS handler: `await browsers.pop(session_id).close()` → `browser_panel_close` → panel hides

## Error Handling

- **Chrome fails to start** → `PersistentBrowser.create` raises → WS handler catches, sends an `error` event, nothing added to the dict.
- **Chrome dies unexpectedly** (CDP disconnect) → `BrowserStream._receive_loop` exits → `_frame_task` notices → `PersistentBrowser.on_closed` callback fires → WS handler pops from dict, sends `browser_panel_close` with a log line.
- **Second agent while one is running** → `pb._busy` is True → `run_agent` raises `BrowserBusyError` → coordinator gets a tool result "browser is busy finishing the previous task."
- **Browser input with no persistent browser** → dropped with a warning (same as today).

## Files to Modify

### Backend
- `src/phanos/browser_agent.py` — add `PersistentBrowser` class; refactor `run_browser_task` into a thin wrapper; keep helpers unchanged.
- `src/phanos/web/app.py` — add `browsers` dict; `_ensure_browser`, `_forward_frames` helpers; replace `run_browser_bg` closure body; update `load_session` handler; new `browser_close` handler; update browser-input routing; WS-close cleanup.
- `src/phanos/chat.py` — drop `active_browser_stream`; slim `run_browser_subagent` to a sentinel shim.

### Frontend (new files)
- `frontend/src/components/chat/BrowserPanel.tsx`
- `frontend/src/components/layout/ResizableSplit.tsx`

### Frontend (modified)
- `frontend/src/components/chat/ChatView.tsx` — wrap content in `ResizableSplit`, thread `livePanel` / `closeBrowserPanel`.
- `frontend/src/components/chat/BrowserCard.tsx` — strip live-mode code paths.
- `frontend/src/components/chat/MessageBubble.tsx` — remove `liveFrame` prop threading.
- `frontend/src/hooks/useChat.ts` — add `livePanel` state, new event handlers, `closeBrowserPanel` action.
- `frontend/src/lib/ws.ts` — extend `ServerMessage` union.

## Testing

### Backend

`tests/test_persistent_browser.py` (new) — gated behind `pytest.mark.browser` so CI can skip when Chromium is missing:

1. `PersistentBrowser.create` starts Chrome and returns a live instance.
2. `close()` is idempotent and tolerates Chrome already dead.
3. `run_agent()` sets `_busy` during execution and clears it in a finally on exception.

### Manual end-to-end walkthrough

1. Start server, open a new chat. Panel must NOT be visible.
2. Ask "go to amazon.com and search for bed lamps". Panel slides in at the top, Chrome live view appears, chat moves to the bottom pane.
3. After the agent finishes, an inline `BrowserCard` appears in the chat with completed steps; top panel still shows Chrome at the search results page.
4. Click the panel — cursor behaves, scroll works, typing goes to the focused element.
5. Drag the divider; refresh the page — panel gone (WS disconnect), but localStorage-persisted divider height applies on the next panel open.
6. Start a browser task in session A. Switch to session B — panel disappears. Switch back to A — panel reappears with the same Chrome still running.
7. Click × on the panel — panel disappears. `ps aux | grep chrome` — process gone.
8. Two sessions with active browsers — viewing A shows A's Chrome, viewing B shows B's, never cross-contaminating.
9. Close the entire browser tab — no Chrome processes left behind.
