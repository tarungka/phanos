export type ServerMessage =
  | { type: "token"; content: string }
  | { type: "thinking"; content: string }
  | { type: "done" }
  | { type: "response"; content: string }
  | { type: "tool_call"; name: string; arguments: Record<string, unknown>; result: string }
  | { type: "tools"; content: string[] }
  | { type: "info"; content: string }
  | { type: "error"; content: string }
  | { type: "usage"; prompt_tokens: number; completion_tokens: number; total_tokens: number; context_window: number }
  | { type: "compacted"; summary: string; tokens_saved: number }
  | { type: "session_loaded"; session_id: string; messages: Array<{role: string; content: string; tool_calls?: unknown[]}> }
  | { type: "session_created"; session_id: string }
  | { type: "approval_request"; tool_call_id: string; name: string; arguments: Record<string, unknown> }
  | { type: "subagent_start"; task: string; tools: string[] }
  | { type: "subagent_thinking"; content: string }
  | { type: "subagent_tool_call"; name: string; arguments: Record<string, unknown>; result: string }
  | { type: "subagent_done"; result: string }
  | { type: "subagent_screenshot"; image: string; action: string; thinking: string; step: number; url: string; duration: number }
  | { type: "subagent_browser_log"; message: string; level: string }
  | { type: "browser_frame"; data: string; timestamp: number }
  | { type: "timeline_summary"; message_id: string; summary: string }
  | { type: "browser_panel_open"; session_id: string; last_frame?: string | null }
  | { type: "browser_panel_frame"; data: string; timestamp: number }
  | { type: "browser_panel_step"; image: string; action: string; thinking: string; step: number; url: string; duration: number }
  | { type: "browser_panel_log"; message: string; level: string }
  | { type: "browser_panel_busy"; busy: boolean }
  | { type: "browser_panel_done"; result: string; steps: Array<{ image: string; action: string; thinking: string; step: number; url: string; duration: number }> }
  | { type: "browser_panel_await"; reason: string; original_task: string }
  | { type: "browser_panel_close" };

export type ConnectionStatus = "connecting" | "connected" | "disconnected";

export type WSOptions = {
  onMessage: (msg: ServerMessage) => void;
  onStatusChange: (status: ConnectionStatus) => void;
};

export function createWebSocket(options: WSOptions) {
  let ws: WebSocket | null = null;
  let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  let intentionalClose = false;

  function connect() {
    intentionalClose = false;
    options.onStatusChange("connecting");

    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    ws = new WebSocket(`${proto}//${window.location.host}/ws/chat`);

    ws.onopen = () => {
      options.onStatusChange("connected");
    };

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data) as ServerMessage;
        options.onMessage(data);
      } catch {
        // ignore malformed messages
      }
    };

    ws.onclose = () => {
      options.onStatusChange("disconnected");
      if (!intentionalClose) {
        reconnectTimer = setTimeout(connect, 2000);
      }
    };

    ws.onerror = () => {
      ws?.close();
    };
  }

  function send(message: string, options?: { thinking?: boolean }) {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ message, ...options }));
    }
  }

  function sendRaw(data: Record<string, unknown>) {
    if (ws?.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(data));
    }
  }

  function disconnect() {
    intentionalClose = true;
    if (reconnectTimer) clearTimeout(reconnectTimer);
    ws?.close();
  }

  connect();

  return { send, sendRaw, disconnect };
}
