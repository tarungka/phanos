# Phanos — Thinking Mode + Unified Streaming

## Context

Qwen3:14B supports a hybrid thinking mode where the model shows its chain-of-thought reasoning before producing a final answer. Ollama's OpenAI-compatible API exposes this via `reasoning_effort` (request) and `delta.reasoning` (streaming response).

Currently, Phanos has two separate code paths: streaming without tools, and non-streaming with tools. This design unifies them into a single streaming path that supports both thinking and tool calling.

## Goals

1. Stream ALL responses token-by-token (including when tools are active — currently non-streaming)
2. Show Qwen3's thinking/reasoning chain in real-time in the UI
3. Let users toggle thinking on/off via a brain icon in the header
4. Display thinking in a collapsible block above the assistant's answer

## Architecture

- **SDK:** Keep using `openai` Python SDK pointed at Ollama's `/v1/chat/completions`
- **Thinking activation:** Pass `extra_body={"reasoning_effort": "high"}` when thinking is enabled
- **Thinking tokens:** Read from `delta.model_extra.get("reasoning")` in streaming chunks (non-standard field)
- **Unified streaming:** One `send()` method handles streaming, thinking, and tool calls

## Backend Changes

### config.py

Add:
```python
DEFAULT_THINKING_ENABLED = True
```

### chat.py — Unified send() method

Remove `send_streaming()`. Replace both methods with a single `send()`:

**Yield types:**
```python
@dataclass
class ThinkingChunk:
    content: str

@dataclass
class ContentChunk:
    content: str

@dataclass
class StreamDone:
    pass

@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    result: str = ""
```

`send()` signature:
```python
async def send(
    self,
    user_message: str,
    mcp_bridge: MCPBridge | None = None,
    thinking: bool = False,
) -> AsyncGenerator[ThinkingChunk | ContentChunk | ToolCall | StreamDone, None]:
```

**Algorithm:**
```
for iteration in range(MAX_TOOL_ITERATIONS):
    Build request:
      - model, messages, stream=True
      - tools (if mcp_bridge has tools)
      - extra_body={"reasoning_effort": "high"} if thinking=True

    Stream response:
      - Accumulate full_content, full_thinking, tool_calls_acc
      - For each chunk:
        - If delta has reasoning → yield ThinkingChunk(reasoning)
        - If delta has content → yield ContentChunk(content)
        - If delta has tool_calls → accumulate into tool_calls_acc

    After stream ends:
      - Append assistant message to history (with thinking + content + tool_calls)
      - If tool_calls_acc is not empty:
        - For each tool call: execute via mcp_bridge, yield ToolCall, append tool result to history
        - Continue loop (model will process tool results)
      - Else:
        - yield StreamDone()
        - break (final response complete)
```

**Streaming tool call accumulation:** When streaming with tools, the OpenAI API sends tool calls as incremental deltas:
- `delta.tool_calls[i].index` identifies which tool call
- `delta.tool_calls[i].function.name` (first chunk only)
- `delta.tool_calls[i].function.arguments` (accumulated across chunks)
- Tool call ID comes in the first chunk for each tool

We accumulate these into a dict keyed by index, then execute once the stream ends.

**Conversation history for thinking:** When storing assistant messages, include the thinking content so the model has context for multi-turn:
```python
self._messages.append({
    "role": "assistant",
    "content": full_content,
    # Ollama needs thinking in the message for multi-turn context
})
```

Note: The OpenAI SDK may not support a `reasoning` field in the message dict for history. If Ollama needs thinking context, we can prepend it to content or rely on the model's internal state. Test this during implementation.

### app.py — WebSocket handler updates

The handler gets simpler — one path instead of two:

```python
async for item in chat.send(user_message, mcp_bridge=bridge, thinking=thinking_enabled):
    if isinstance(item, ThinkingChunk):
        await ws.send_text(json.dumps({"type": "thinking", "content": item.content}))
    elif isinstance(item, ContentChunk):
        await ws.send_text(json.dumps({"type": "token", "content": item.content}))
    elif isinstance(item, ToolCall):
        await ws.send_text(json.dumps({
            "type": "tool_call",
            "name": item.name,
            "arguments": item.arguments,
            "result": item.result[:2000],
        }))
    elif isinstance(item, StreamDone):
        await ws.send_text(json.dumps({"type": "done"}))
```

**Client message format change:**
```json
{"message": "user text", "thinking": true}
```

The `thinking` field is optional, defaults to `false`.

## WebSocket Protocol

### New message types

```json
{"type": "thinking", "content": "Let me analyze this..."}
```

Sent during the thinking phase. Thinking tokens always arrive before content tokens within a single model call. If there are tool calls, the sequence may repeat (thinking → content/tool_calls → thinking → content for the follow-up).

### Updated stream order per turn

1. `thinking` messages (0+) — only if thinking enabled
2. `token` messages (content streaming)
3. `tool_call` messages (0+) — if tools were invoked
4. Steps 1-3 may repeat if the model calls tools and then responds
5. `done` — always sent at the end

### Unchanged types

- `token` — content streaming (same as before)
- `done` — response complete (same as before)
- `tool_call` — tool invocation result (same as before)
- `tools` — tool list (same as before)
- `info` — system info (same as before)
- `error` — errors (same as before)

### Client → Server

```json
{"message": "user text", "thinking": true}
```

## Frontend Changes

### ws.ts — New message type

Add to `ServerMessage` union:
```typescript
| { type: "thinking"; content: string }
```

### useChat.ts — Thinking state

Update `ChatMessage` type:
```typescript
export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "info" | "error";
  content: string;
  thinking?: string;
  toolCalls?: ToolCallData[];
  isStreaming?: boolean;
  isThinking?: boolean;
};
```

New state:
```typescript
const [thinkingEnabled, setThinkingEnabled] = useState(true);
```

Handle `thinking` message type:
- If no current streaming message, create one with `isThinking: true`
- Accumulate into `message.thinking` field
- When first `token` arrives after thinking, set `isThinking: false`

Update `sendMessage` to include thinking flag:
```typescript
wsRef.current?.send(JSON.stringify({ message: text, thinking: thinkingEnabled }));
```

Expose `thinkingEnabled` and `setThinkingEnabled` from the hook.

### New component: ThinkingBlock.tsx

Location: `frontend/src/components/chat/ThinkingBlock.tsx`

A collapsible block that shows the model's reasoning:
- **While thinking (`isThinking: true`):** Expanded, shows streaming thinking text with a pulsing brain icon and elapsed time counter
- **After thinking (`isThinking: false`):** Auto-collapses, shows "Thought for Xs" as the collapsed header
- User can click to expand/collapse manually
- Muted text color, slightly smaller font than the answer
- Uses shadcn `Collapsible` component

### Updated MessageBubble.tsx

If `message.thinking` exists, render `ThinkingBlock` above the content bubble:
```tsx
{message.thinking && (
  <ThinkingBlock
    content={message.thinking}
    isThinking={message.isThinking ?? false}
  />
)}
```

### Updated ChatView.tsx

Add brain toggle button in header next to theme toggle:
```tsx
<Button
  variant={thinkingEnabled ? "default" : "ghost"}
  size="icon"
  onClick={() => setThinkingEnabled(!thinkingEnabled)}
>
  <Brain className="h-4 w-4" />
</Button>
```

## Verification

1. **Thinking mode off, no tools:** Send a message → should stream tokens as before, no thinking block
2. **Thinking mode on, no tools:** Send a message → should see ThinkingBlock expand with reasoning, then auto-collapse, then answer streams below
3. **Thinking mode on, with tools:** Ask "list files in /tmp" → should see thinking, then tool call card, then thinking again (for processing results), then streamed answer
4. **Thinking mode off, with tools:** Ask "list files in /tmp" → tool call + streamed answer, no thinking
5. **Toggle mid-conversation:** Toggle thinking on/off between messages → each message respects the current toggle state
6. **ThinkingBlock interaction:** Click collapsed thinking block → expands to show full reasoning. Click again → collapses.
