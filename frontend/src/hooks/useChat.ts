import { useCallback, useEffect, useRef, useState } from "react";
import { createWebSocket } from "@/lib/ws";
import type { ConnectionStatus, ServerMessage } from "@/lib/ws";

export type ToolCallData = {
  name: string;
  arguments: Record<string, unknown>;
  result: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant" | "info" | "error";
  content: string;
  toolCalls?: ToolCallData[];
  isStreaming?: boolean;
  thinking?: string;
  isThinking?: boolean;
  tokens?: number;
  responseTime?: number;
  subAgentTask?: string;
  subAgentTools?: string[];
  isSubAgentWorking?: boolean;
  subAgentThinking?: string;
  subAgentSteps?: Array<{ type: "tool_call"; name: string; arguments: Record<string, unknown>; result: string }>;
  browserScreenshots?: Array<{ image: string; action: string; thinking: string; step: number; url: string; duration: number }>;
  browserLogs?: Array<{ message: string; level: string }>;
  isBrowsing?: boolean;
  browserLiveFrame?: string;
  imagePreview?: string;
};

let msgId = 0;
function nextId() {
  return `msg-${++msgId}`;
}

export function useChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [isStreaming, setIsStreaming] = useState(false);
  const [tools, setTools] = useState<string[]>([]);
  const [thinkingEnabled, setThinkingEnabled] = useState(true);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessionList, setSessionList] = useState<Array<{id: string; title: string; updated_at: number; message_count: number}>>([]);
  const wsRef = useRef<ReturnType<typeof createWebSocket> | null>(null);
  const streamingIdRef = useRef<string | null>(null);
  const sendTimeRef = useRef<number>(0);
  const [pendingApproval, setPendingApproval] = useState<{
    toolCallId: string;
    name: string;
    arguments: Record<string, unknown>;
  } | null>(null);
  const [tokenUsage, setTokenUsage] = useState<{
    promptTokens: number;
    completionTokens: number;
    totalTokens: number;
    contextWindow: number;
  } | null>(null);
  const [timelineSummaries, setTimelineSummaries] = useState<Array<{message_id: string; summary: string}>>([]);
  const [livePanel, setLivePanel] = useState<{
    sessionId: string;
    frame: string | null;
    logs: Array<{ message: string; level: string }>;
    isBusy: boolean;
    url?: string;
    awaiting?: { reason: string; originalTask: string } | null;
  } | null>(null);

  const fetchSessions = useCallback(async () => {
    try {
      const res = await fetch("/api/sessions");
      const data = await res.json();
      setSessionList(data);
    } catch {}
  }, []);

  const handleMessage = useCallback((msg: ServerMessage) => {
    switch (msg.type) {
      case "thinking": {
        if (!streamingIdRef.current) {
          const id = nextId();
          streamingIdRef.current = id;
          setMessages((prev) => [
            ...prev,
            { id, role: "assistant", content: "", isStreaming: true, isThinking: true, thinking: msg.content },
          ]);
        } else {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === streamingIdRef.current
                ? { ...m, thinking: (m.thinking ?? "") + msg.content }
                : m
            )
          );
        }
        break;
      }

      case "token": {
        if (!streamingIdRef.current) {
          const id = nextId();
          streamingIdRef.current = id;
          setMessages((prev) => [
            ...prev,
            { id, role: "assistant", content: msg.content, isStreaming: true },
          ]);
        } else {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === streamingIdRef.current
                ? { ...m, content: m.content + msg.content, isThinking: false }
                : m
            )
          );
        }
        break;
      }

      case "done": {
        const elapsed = Date.now() - sendTimeRef.current;
        if (streamingIdRef.current) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === streamingIdRef.current
                ? { ...m, isStreaming: false, responseTime: elapsed }
                : m
            )
          );
          streamingIdRef.current = null;
        }
        setIsStreaming(false);
        fetchSessions();
        break;
      }

      case "usage": {
        setTokenUsage({
          promptTokens: msg.prompt_tokens,
          completionTokens: msg.completion_tokens,
          totalTokens: msg.total_tokens,
          contextWindow: msg.context_window,
        });
        // Attach token count to last assistant message
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            return prev.map((m, i) =>
              i === lastIdx ? { ...m, tokens: msg.completion_tokens } : m
            );
          }
          return prev;
        });
        break;
      }

      case "compacted": {
        setMessages((prev) => [
          ...prev,
          { id: nextId(), role: "info", content: `Conversation compacted — saved ~${msg.tokens_saved} tokens` },
        ]);
        break;
      }

      case "response": {
        setMessages((prev) => {
          const lastMsg = prev[prev.length - 1];
          if (lastMsg && lastMsg.role === "assistant" && lastMsg.toolCalls?.length) {
            return prev.map((m, i) =>
              i === prev.length - 1 ? { ...m, content: msg.content } : m
            );
          }
          return [...prev, { id: nextId(), role: "assistant", content: msg.content }];
        });
        setIsStreaming(false);
        break;
      }

      case "tool_call": {
        const toolCall: ToolCallData = { name: msg.name, arguments: msg.arguments, result: msg.result };
        setMessages((prev) => {
          const lastMsg = prev[prev.length - 1];
          if (lastMsg && lastMsg.role === "assistant") {
            return prev.map((m, i) =>
              i === prev.length - 1
                ? {
                    ...m,
                    toolCalls: [...(m.toolCalls || []), toolCall],
                    isSubAgentWorking: msg.name === "delegate" ? false : m.isSubAgentWorking,
                  }
                : m
            );
          }
          return [
            ...prev,
            { id: nextId(), role: "assistant", content: "", toolCalls: [toolCall] },
          ];
        });
        break;
      }

      case "subagent_start": {
        setMessages((prev) => {
          const lastMsg = prev[prev.length - 1];
          if (lastMsg && lastMsg.role === "assistant") {
            return prev.map((m, i) =>
              i === prev.length - 1
                ? { ...m, subAgentTask: msg.task, subAgentTools: msg.tools, isSubAgentWorking: true }
                : m
            );
          }
          return [
            ...prev,
            { id: nextId(), role: "assistant", content: "", subAgentTask: msg.task, subAgentTools: msg.tools, isSubAgentWorking: true },
          ];
        });
        break;
      }

      case "tools": {
        setTools(msg.content);
        break;
      }

      case "info": {
        setMessages((prev) => [
          ...prev,
          { id: nextId(), role: "info", content: msg.content },
        ]);
        setIsStreaming(false);
        break;
      }

      case "error": {
        setMessages((prev) => [
          ...prev,
          { id: nextId(), role: "error", content: msg.content },
        ]);
        setIsStreaming(false);
        break;
      }

      case "session_loaded": {
        // Reconstruct full conversation with tool calls from backend message history
        const loaded: ChatMessage[] = [];
        const backendMsgs = msg.messages as Array<{
          role: string;
          content?: string | null;
          tool_calls?: Array<{ id: string; function: { name: string; arguments: string } }>;
          tool_call_id?: string;
        }>;

        // Build a map of tool results by tool_call_id
        const toolResults: Record<string, string> = {};
        for (const m of backendMsgs) {
          if (m.role === "tool" && m.tool_call_id) {
            toolResults[m.tool_call_id] = m.content || "";
          }
        }

        for (const m of backendMsgs) {
          if (m.role === "system" || m.role === "tool") continue;

          if (m.role === "user") {
            // Handle multimodal messages (content can be array with text + image_url)
            let userContent = "";
            let userImage: string | undefined;
            if (Array.isArray(m.content)) {
              for (const part of m.content as Array<{type: string; text?: string; image_url?: {url: string}}>) {
                if (part.type === "text") userContent += part.text || "";
                if (part.type === "image_url") userImage = part.image_url?.url;
              }
            } else {
              userContent = (m.content as string) || "";
            }
            loaded.push({ id: nextId(), role: "user", content: userContent, imagePreview: userImage });
          } else if (m.role === "assistant") {
            const chatMsg: ChatMessage = {
              id: nextId(),
              role: "assistant",
              content: m.content || "",
            };

            // Reconstruct tool calls with their results
            if (m.tool_calls && m.tool_calls.length > 0) {
              const isDelegate = m.tool_calls.some(tc => tc.function.name === "delegate");
              if (isDelegate) {
                // Reconstruct sub-agent info
                for (const tc of m.tool_calls) {
                  if (tc.function.name === "delegate") {
                    try {
                      const args = JSON.parse(tc.function.arguments);
                      chatMsg.subAgentTask = args.task || "";
                      chatMsg.subAgentTools = args.tools || [];
                      chatMsg.isSubAgentWorking = false;
                      // The delegate result is in the tool results map
                      // We don't have the individual sub-agent steps in history,
                      // but we show the final result as a tool call
                    } catch {}
                  }
                }
              } else {
                chatMsg.toolCalls = m.tool_calls.map(tc => {
                  let args: Record<string, unknown> = {};
                  try { args = JSON.parse(tc.function.arguments); } catch {}
                  return {
                    name: tc.function.name,
                    arguments: args,
                    result: toolResults[tc.id] || "",
                  };
                });
              }
            }

            loaded.push(chatMsg);
          }
        }
        setMessages(loaded);
        setSessionId(msg.session_id);
        setTimelineSummaries((msg as Record<string, unknown>).timeline_summaries as Array<{message_id: string; summary: string}> ?? []);
        fetchSessions();
        break;
      }

      case "session_created": {
        setSessionId(msg.session_id);
        fetchSessions();
        break;
      }

      case "approval_request": {
        setPendingApproval({
          toolCallId: msg.tool_call_id,
          name: msg.name,
          arguments: msg.arguments,
        });
        break;
      }

      case "subagent_thinking": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            return prev.map((m, i) =>
              i === lastIdx
                ? { ...m, subAgentThinking: (m.subAgentThinking || "") + msg.content }
                : m
            );
          }
          return prev;
        });
        break;
      }

      case "subagent_tool_call": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            const step = { type: "tool_call" as const, name: msg.name, arguments: msg.arguments, result: msg.result };
            return prev.map((m, i) =>
              i === lastIdx
                ? { ...m, subAgentSteps: [...(m.subAgentSteps || []), step] }
                : m
            );
          }
          return prev;
        });
        break;
      }

      case "subagent_screenshot": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            const screenshots = [...(prev[lastIdx].browserScreenshots || []), {
              image: msg.image,
              action: msg.action,
              thinking: msg.thinking,
              step: msg.step,
              url: msg.url,
              duration: msg.duration,
            }];
            return prev.map((m, i) =>
              i === lastIdx ? { ...m, browserScreenshots: screenshots, isBrowsing: true } : m
            );
          }
          return prev;
        });
        break;
      }

      case "subagent_browser_log": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            const logs = [...(prev[lastIdx].browserLogs || []), {
              message: msg.message,
              level: msg.level,
            }];
            return prev.map((m, i) =>
              i === lastIdx ? { ...m, browserLogs: logs } : m
            );
          }
          return prev;
        });
        break;
      }

      case "subagent_done": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            return prev.map((m, i) =>
              i === lastIdx ? { ...m, isBrowsing: false, isSubAgentWorking: false } : m
            );
          }
          return prev;
        });
        break;
      }

      case "timeline_summary": {
        setTimelineSummaries((prev) => [...prev, { message_id: msg.message_id, summary: msg.summary }]);
        break;
      }

      case "browser_frame": {
        setMessages((prev) => {
          const lastIdx = prev.length - 1;
          if (lastIdx >= 0 && prev[lastIdx].role === "assistant") {
            return prev.map((m, i) =>
              i === lastIdx ? { ...m, browserLiveFrame: msg.data, isBrowsing: true } : m
            );
          }
          return prev;
        });
        break;
      }

      case "browser_panel_open": {
        setLivePanel((prev) => ({
          sessionId: msg.session_id,
          frame: msg.last_frame ?? prev?.frame ?? null,
          logs: prev && prev.sessionId === msg.session_id ? prev.logs : [],
          isBusy: false,
          url: prev && prev.sessionId === msg.session_id ? prev.url : undefined,
          awaiting: prev && prev.sessionId === msg.session_id ? prev.awaiting : null,
        }));
        break;
      }
      case "browser_panel_await": {
        setLivePanel((prev) => prev ? {
          ...prev,
          isBusy: false,
          awaiting: { reason: msg.reason, originalTask: msg.original_task },
        } : prev);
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
        setLivePanel((prev) => prev ? {
          ...prev,
          isBusy: msg.busy,
          // Starting a new agent run clears any paused-await state
          awaiting: msg.busy ? null : prev.awaiting,
        } : prev);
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
    }
  }, [fetchSessions]);

  useEffect(() => {
    const ws = createWebSocket({
      onMessage: handleMessage,
      onStatusChange: setStatus,
    });
    wsRef.current = ws;
    fetchSessions();
    return () => ws.disconnect();
  }, [handleMessage, fetchSessions]);

  const loadSession = useCallback((id: string) => {
    setMessages([]);
    setTokenUsage(null);
    setTimelineSummaries([]);
    wsRef.current?.sendRaw({ type: "load_session", session_id: id });
  }, []);

  const newSession = useCallback(() => {
    setMessages([]);
    setTokenUsage(null);
    setTimelineSummaries([]);
    setSessionId(null);
    wsRef.current?.sendRaw({ type: "new_session" });
  }, []);

  const deleteSession = useCallback(async (id: string) => {
    await fetch(`/api/sessions/${id}`, { method: "DELETE" });
    if (sessionId === id) {
      setSessionId(null);
      setMessages([]);
    }
    fetchSessions();
  }, [sessionId, fetchSessions]);

  const sendMessage = useCallback(
    (text: string, image?: { name: string; dataUrl: string }) => {
      if (!text.trim()) return;
      if (!sessionId) {
        wsRef.current?.sendRaw({ type: "new_session" });
      }
      setMessages((prev) => [
        ...prev,
        { id: nextId(), role: "user", content: text, imagePreview: image?.dataUrl },
      ]);
      setIsStreaming(true);
      streamingIdRef.current = null;
      sendTimeRef.current = Date.now();
      if (image) {
        wsRef.current?.sendRaw({ message: text, thinking: thinkingEnabled, image: image.dataUrl });
      } else {
        wsRef.current?.send(text, { thinking: thinkingEnabled });
      }
    },
    [thinkingEnabled, sessionId]
  );

  const respondToApproval = useCallback((approved: boolean) => {
    wsRef.current?.sendRaw({ type: "approval_response", approved });
    setPendingApproval(null);
  }, []);

  const sendBrowserInput = useCallback((event: Record<string, unknown>) => {
    wsRef.current?.sendRaw(event);
  }, []);

  const closeBrowserPanel = useCallback(() => {
    wsRef.current?.sendRaw({ type: "browser_close" });
  }, []);

  const resumeBrowserPanel = useCallback(() => {
    // Clear the await banner optimistically and fire a continuation chat message.
    // The coordinator will delegate a fresh browser run, which reuses the
    // existing PersistentBrowser (Chrome is already in the post-OTP state).
    setLivePanel((prev) => prev ? { ...prev, awaiting: null } : prev);
    const originalTask = (livePanel as typeof livePanel)?.awaiting?.originalTask ?? "";
    const resumeText = originalTask
      ? `I've completed the verification step in the browser. Please continue the previous task: ${originalTask}`
      : "I've completed the verification step in the browser. Please continue where you left off.";
    setMessages((prev) => [
      ...prev,
      { id: nextId(), role: "user", content: resumeText },
    ]);
    setIsStreaming(true);
    streamingIdRef.current = null;
    sendTimeRef.current = Date.now();
    wsRef.current?.send(resumeText, { thinking: thinkingEnabled });
  }, [livePanel, thinkingEnabled]);

  const stopMessage = useCallback(() => {
    wsRef.current?.sendRaw({ type: "stop" });
  }, []);

  const clearChat = useCallback(() => {
    setMessages([]);
    wsRef.current?.send("/clear");
  }, []);

  const requestTools = useCallback(() => {
    wsRef.current?.send("/tools");
  }, []);

  return {
    messages,
    sendMessage,
    stopMessage,
    clearChat,
    requestTools,
    status,
    isStreaming,
    tools,
    thinkingEnabled,
    setThinkingEnabled,
    tokenUsage,
    sessionId,
    sessionList,
    loadSession,
    newSession,
    deleteSession,
    fetchSessions,
    pendingApproval,
    respondToApproval,
    sendBrowserInput,
    livePanel,
    closeBrowserPanel,
    resumeBrowserPanel,
    timelineSummaries,
  };
}
