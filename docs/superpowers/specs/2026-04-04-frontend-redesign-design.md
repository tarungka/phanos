# Phanos Frontend Redesign — React + shadcn/ui

## Context

The current Phanos web UI is a single vanilla HTML/JS file. It works but lacks polish. The goal is to replace it with a proper React frontend that has:
- Rich tool call visibility (collapsible cards showing tool name, args, results)
- Syntax-highlighted code display (Shiki)
- File tree rendering for directory listings
- Diff view for file modifications
- Minimal/clean visual design (Linear/Vercel aesthetic)

## Architecture

- **Framework:** Vite + React + TypeScript
- **UI library:** shadcn/ui (new-york style)
- **Syntax highlighting:** Shiki (VS Code-quality, WASM-based)
- **Diff display:** react-diff-viewer-continued
- **Markdown:** react-markdown + rehype-raw
- **Styling:** TailwindCSS (via shadcn)
- **Backend integration:** WebSocket to existing FastAPI backend (no API changes needed)

### Why not Preact?

shadcn/ui depends on Radix UI, which breaks under `preact/compat` (dialogs, selects, popovers fail). React is the only reliable option for shadcn.

## Project Structure

```
phanos/
├── frontend/                        # Vite + React app
│   ├── package.json
│   ├── tsconfig.json
│   ├── vite.config.ts               # Proxy /ws/* to FastAPI in dev
│   ├── index.html
│   ├── components.json              # shadcn config
│   └── src/
│       ├── main.tsx
│       ├── App.tsx                   # Root layout
│       ├── globals.css              # Tailwind + shadcn theme
│       ├── lib/
│       │   ├── utils.ts             # shadcn cn() helper
│       │   └── ws.ts                # WebSocket connection manager
│       ├── components/
│       │   ├── ui/                  # shadcn components (auto-generated)
│       │   ├── chat/
│       │   │   ├── ChatView.tsx     # Main chat container
│       │   │   ├── MessageList.tsx  # Scrollable message list
│       │   │   ├── MessageBubble.tsx # User/assistant message rendering
│       │   │   ├── ChatInput.tsx    # Input bar with send button
│       │   │   └── ToolCallCard.tsx # Collapsible tool call display
│       │   ├── code/
│       │   │   ├── CodeBlock.tsx    # Shiki syntax-highlighted code
│       │   │   ├── FileTree.tsx     # Directory tree view
│       │   │   └── DiffView.tsx     # Side-by-side diff display
│       │   └── Sidebar.tsx          # Tool list + settings
│       └── hooks/
│           └── useChat.ts           # Chat state + WebSocket logic
├── src/phanos/web/
│   ├── app.py                       # Updated: serves frontend/dist/ in prod
│   └── (static/ removed)
```

## WebSocket Protocol (Existing — No Changes)

**Client → Server:**
```json
{"message": "<string>"}         // user message
{"message": "/clear"}           // reset conversation
{"message": "/tools"}           // list available tools
```

**Server → Client:**
```json
{"type": "token", "content": "<string>"}                              // streaming token
{"type": "done"}                                                       // end of stream
{"type": "response", "content": "<string>"}                           // complete response (tool mode)
{"type": "tool_call", "name": "...", "arguments": {...}, "result": "..."} // tool execution
{"type": "tools", "content": ["tool1", "tool2"]}                      // tool list
{"type": "info", "content": "<string>"}                               // info message
{"type": "error", "content": "<string>"}                              // error message
```

## Components

### `useChat` Hook

Central state management for the chat:
- Manages WebSocket lifecycle (connect, auto-reconnect on close)
- Holds `messages` array — each message:
  ```ts
  type ChatMessage = {
    id: string;
    role: "user" | "assistant" | "info" | "error";
    content: string;
    toolCalls?: ToolCallData[];
    isStreaming?: boolean;
  };
  type ToolCallData = {
    name: string;
    arguments: Record<string, unknown>;
    result: string;
  };
  ```
- Handles all server message types, accumulating streaming tokens into a single message
- Exposes: `messages`, `sendMessage(text)`, `clearChat()`, `isConnected`, `isStreaming`, `tools`

### `ChatView`

Main layout component:
- Full-height flex column
- `MessageList` fills available space (scrollable)
- `ChatInput` fixed at bottom
- Optional `Sidebar` toggled with a button

### `MessageBubble`

Renders a single message:
- **User messages:** Right-aligned, subtle gray background, plain text
- **Assistant messages:** Left-aligned, white/card background. Content rendered as Markdown via react-markdown. Code fences inside markdown use `CodeBlock` instead of plain `<pre>`.
- **Info/error messages:** Centered, muted styling
- Below assistant messages, any `toolCalls[]` render as `ToolCallCard` components

### `ToolCallCard`

Collapsible card for each tool invocation (shadcn `Collapsible` + `Card`):
- **Header (always visible):** Tool icon + tool name + chevron toggle
- **Expanded content:**
  - Arguments: JSON pretty-printed in a small `CodeBlock` (language: json)
  - Result: Intelligent rendering based on content detection:
    - If result looks like a directory listing → `FileTree`
    - If result looks like file contents (has a known extension or code patterns) → `CodeBlock` with language detection
    - If result contains diff markers (`---`, `+++`, `@@`) → `DiffView`
    - Otherwise → plain text in a scrollable area

### `CodeBlock`

Syntax-highlighted code display:
- Uses Shiki with `github-light` theme (light mode) / `github-dark` (dark mode)
- Language auto-detected from file extension or specified explicitly
- Line numbers on the left
- Copy-to-clipboard button in top-right corner
- Filename header when available (e.g., "main.py")
- Wrapped in a shadcn `Card` with rounded corners and subtle border

### `FileTree`

Directory listing display:
- Tree structure with folder/file icons (lucide-react icons)
- Collapsible directories (shadcn accordion pattern)
- Indentation for nesting depth
- File type icons based on extension
- Click to expand/collapse directories

### `DiffView`

File change visualization:
- Uses react-diff-viewer-continued
- Unified or split view (toggleable)
- Green/red highlighting for additions/removals
- Line numbers on both sides
- Filename header
- Styled to match the minimal theme

## Visual Design

**Theme: Minimal / Clean (Linear/Vercel-inspired)**

- shadcn `new-york` style variant
- Light mode default, dark mode via system preference
- Background: white (`#ffffff`) / dark (`#09090b`)
- Card backgrounds: subtle gray (`#fafafa`) / dark (`#0a0a0a`)
- Borders: 1px, very low contrast (`#e5e5e5` / `#262626`)
- Text: near-black (`#0a0a0a`) / near-white (`#fafafa`)
- Accent: muted blue for links/active states
- Font: system font stack for body, `JetBrains Mono` or system monospace for code
- Generous padding and whitespace
- Smooth transitions on expand/collapse (200ms ease)
- No shadows except subtle on floating elements

## Development Workflow

- **Dev mode:** `cd frontend && npm run dev` runs Vite on port 5173. Vite config proxies `/ws/*` to `localhost:8000` (FastAPI).
- **Production:** `npm run build` outputs to `frontend/dist/`. FastAPI serves this directory as static files.
- Backend `app.py` updated to detect and serve `frontend/dist/` if it exists, falling back to a "run npm build" message otherwise.

## Verification

1. `cd frontend && npm install && npm run dev` — Vite dev server starts
2. `python -m phanos.web.app` — FastAPI starts on 8000
3. Open `http://localhost:5173` — chat UI loads, WebSocket connects
4. Send a message — streamed response appears with markdown rendering
5. Ask model to use a tool (e.g., "list files in /tmp") — ToolCallCard appears with FileTree
6. Ask model to read a file — CodeBlock renders with syntax highlighting
7. Toggle dark/light mode — theme switches cleanly
8. `npm run build` — production build works
9. Open `http://localhost:8000` — serves the built frontend correctly
