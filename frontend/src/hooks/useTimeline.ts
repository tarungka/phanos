import { useMemo, useState, useCallback, useEffect } from "react";
import type { ChatMessage } from "./useChat";

export type TimelineEvent = {
  id: string;
  messageId: string;
  type: "greeting" | "query" | "tool_use" | "sub_agent" | "browsing" | "error" | "compacted";
  title: string;
  detail?: string;
  icon: string;
};

const GREETING_PATTERNS = /^(hi|hello|hey|good\s*(morning|afternoon|evening)|howdy|sup|yo|greetings)\b/i;

function truncate(text: string, max: number): string {
  const clean = text.replace(/\n/g, " ").trim();
  return clean.length <= max ? clean : clean.slice(0, max) + "...";
}

export function useTimeline(
  messages: ChatMessage[],
  summaries?: Array<{ message_id: string; summary: string }>
) {
  const [summaryMap, setSummaryMap] = useState<Map<string, string>>(new Map());

  useEffect(() => {
    if (summaries && summaries.length > 0) {
      setSummaryMap((prev) => {
        const next = new Map(prev);
        for (const s of summaries) {
          next.set(s.message_id, s.summary);
        }
        return next;
      });
    }
  }, [summaries]);

  const addSummary = useCallback((messageId: string, summary: string) => {
    setSummaryMap((prev) => new Map(prev).set(messageId, summary));
  }, []);

  const loadSummaries = useCallback((items: Array<{ message_id: string; summary: string }>) => {
    setSummaryMap(new Map(items.map((s) => [s.message_id, s.summary])));
  }, []);

  const events = useMemo<TimelineEvent[]>(() => {
    const result: TimelineEvent[] = [];
    let isFirstUser = true;

    for (const msg of messages) {
      if (msg.role === "user") {
        const summary = summaryMap.get(msg.id);
        const isGreeting = isFirstUser && GREETING_PATTERNS.test(msg.content);
        result.push({
          id: `tl-${msg.id}`,
          messageId: msg.id,
          type: isGreeting ? "greeting" : "query",
          title: summary || truncate(msg.content, 50),
          detail: msg.content,
          icon: isGreeting ? "Hand" : "MessageCircle",
        });
        isFirstUser = false;
      }

      if (msg.role === "assistant" && msg.toolCalls && msg.toolCalls.length > 0) {
        const names = msg.toolCalls.map((tc) => tc.name).join(", ");
        result.push({
          id: `tl-tool-${msg.id}`,
          messageId: msg.id,
          type: "tool_use",
          title: `Used ${truncate(names, 40)}`,
          detail: msg.toolCalls.map((tc) => `${tc.name}(${JSON.stringify(tc.arguments).slice(0, 80)})`).join("\n"),
          icon: "Wrench",
        });
      }

      if (msg.role === "assistant" && msg.subAgentTask) {
        result.push({
          id: `tl-agent-${msg.id}`,
          messageId: msg.id,
          type: "sub_agent",
          title: truncate(msg.subAgentTask, 50),
          detail: msg.subAgentTask,
          icon: "Bot",
        });
      }

      if (msg.role === "assistant" && msg.browserScreenshots && msg.browserScreenshots.length > 0) {
        const url = msg.browserScreenshots[0]?.url || "web page";
        result.push({
          id: `tl-browse-${msg.id}`,
          messageId: msg.id,
          type: "browsing",
          title: `Browsed ${truncate(url, 40)}`,
          detail: `${msg.browserScreenshots.length} screenshots captured`,
          icon: "Globe",
        });
      }

      if (msg.role === "error") {
        result.push({
          id: `tl-err-${msg.id}`,
          messageId: msg.id,
          type: "error",
          title: truncate(msg.content, 50),
          detail: msg.content,
          icon: "AlertCircle",
        });
      }

      if (msg.role === "info" && msg.content.toLowerCase().includes("compacted")) {
        result.push({
          id: `tl-compact-${msg.id}`,
          messageId: msg.id,
          type: "compacted",
          title: "Conversation compacted",
          detail: msg.content,
          icon: "Archive",
        });
      }
    }

    return result;
  }, [messages, summaryMap]);

  return { events, addSummary, loadSummaries };
}
