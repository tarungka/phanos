# Chat Timeline Summarization

## Context

Users have long conversations with Phanos spanning multiple topics — greetings, news inquiries, coffee orders, cab requests, etc. Currently there's no way to see an overview of what happened in a conversation without scrolling through all messages. This feature adds a right-side timeline panel that shows a summarized chain of events, letting users quickly understand and navigate their conversation history.

## Requirements

- **Right side panel** showing a vertical timeline of conversation events
- **Backend LLM-generated summaries** via WebSocket (frontend derives structural events immediately, backend enriches with LLM summaries)
- **Click to scroll** to the corresponding message, **hover for details** tooltip
- **Toggleable via header button** (closed by default), keyboard shortcut `Ctrl+T`

## Architecture: Approach B — Separate `useTimeline` Hook

### Why This Approach

- Follows existing `useSearch` pattern (separate hook deriving from `messages[]`)
- Works immediately with zero backend changes (client-derived events)
- Backend LLM summaries layer on top as an enhancement
- Clean separation of concerns, testable in isolation
- Session restoration is automatic (events derive from loaded messages)

## Data Model

```ts
type TimelineEvent = {
  id: string;               // e.g. "tl-msg-5"
  messageId: string;         // links to ChatMessage.id for scroll-to
  type: "greeting" | "query" | "tool_use" | "sub_agent" | "browsing" | "error" | "compacted";
  title: string;             // short label: "Asked about news", "Ordered coffee"
  detail?: string;           // longer text for hover tooltip
  icon: string;              // Lucide icon name hint
};
```

## Components

### `useTimeline` Hook (`src/hooks/useTimeline.ts`)

- Takes `messages: ChatMessage[]` as input
- Uses `useMemo` to derive `TimelineEvent[]` from messages:
  - User messages -> `"query"` or `"greeting"` events (title = truncated content)
  - Tool calls -> `"tool_use"` events (title = tool names)
  - Sub-agent tasks -> `"sub_agent"` events
  - Browser actions -> `"browsing"` events
  - Error messages -> `"error"` events
  - Compaction info -> `"compacted"` events
- Maintains `Map<string, string>` of backend LLM summaries
- When summary exists for a messageId, replaces truncated title
- Exports: `{ events, addSummary, loadSummaries }`

### WebSocket Extension (`src/lib/ws.ts`)

New message type added to `ServerMessage` union:
```ts
| { type: "timeline_summary"; message_id: string; summary: string }
```

Minimal handler in `useChat.ts` — stores or forwards summaries for `useTimeline` consumption.

`session_loaded` optionally includes `timeline_summaries: Array<{message_id: string; summary: string}>` for restoration.

### `TimelinePanel` Component (`src/components/chat/TimelinePanel.tsx`)

- Structure mirrors `Sidebar.tsx` (border-l, same width pattern)
- Header: "Timeline" title + close button
- Body: `ScrollArea` with vertical event list
- Each event row: Lucide icon + title text + vertical connector line
- Click: calls `onScrollToMessage(event.messageId)`
- Hover: `Tooltip` component shows `detail` text
- Active event highlighted based on current scroll position
- `slide-in-right` animation (mirror of existing `slide-in-left`)

### `ChatView.tsx` Integration

- New state: `timelinePanelOpen` (default `false`)
- Header: `PanelRight` icon button next to thinking/theme buttons
- Layout: `TimelinePanel` rendered after the `flex-1 flex-col` main area
- Scroll-to-message: `scrollToMessageId` state shared between search and timeline
- Keyboard: `Ctrl+T` to toggle, `Escape` to close

## Scroll-to-Message Mechanism

Reuses existing `highlightMessageId` + `scrollIntoView` in `MessageList`. Both search results and timeline clicks set the same `highlightMessageId` state in `ChatView`.

## Files to Modify/Create

### New Files
- `src/hooks/useTimeline.ts` — timeline event derivation hook
- `src/components/chat/TimelinePanel.tsx` — timeline UI component

### Modified Files
- `src/lib/ws.ts` — add `timeline_summary` to `ServerMessage` union
- `src/hooks/useChat.ts` — add `timeline_summary` case, expose summaries
- `src/components/chat/ChatView.tsx` — add toggle state, header button, render panel, wire scroll
- `src/index.css` — add `slide-in-right` animation keyframe

## Verification

1. Start the dev server (`npm run dev`)
2. Open a conversation and send several messages on different topics
3. Toggle the timeline panel with the header button or `Ctrl+T`
4. Verify events appear for each user message and notable assistant actions
5. Click an event — chat should scroll to the corresponding message
6. Hover an event — tooltip should show detail text
7. Load a saved session — timeline should reconstruct from loaded messages
8. Close and reopen the panel — state should persist within the session
