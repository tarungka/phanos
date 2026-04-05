import { useState, useCallback, useMemo } from "react";
import type { ChatMessage } from "./useChat";

export function useSearch(messages: ChatMessage[]) {
  const [query, setQuery] = useState("");
  const [currentIndex, setCurrentIndex] = useState(0);

  const matches = useMemo(() => {
    if (!query.trim()) return [];
    const q = query.toLowerCase();
    const results: { messageId: string }[] = [];
    for (const msg of messages) {
      if (msg.content?.toLowerCase().includes(q) ||
          msg.thinking?.toLowerCase().includes(q) ||
          msg.toolCalls?.some(tc => tc.result?.toLowerCase().includes(q))) {
        results.push({ messageId: msg.id });
      }
    }
    return results;
  }, [messages, query]);

  const search = useCallback((q: string) => {
    setQuery(q);
    setCurrentIndex(0);
  }, []);

  const next = useCallback(() => {
    if (matches.length > 0) setCurrentIndex((i) => (i + 1) % matches.length);
  }, [matches.length]);

  const prev = useCallback(() => {
    if (matches.length > 0) setCurrentIndex((i) => (i - 1 + matches.length) % matches.length);
  }, [matches.length]);

  return {
    query,
    search,
    matchCount: matches.length,
    currentIndex,
    currentMatchMessageId: matches[currentIndex]?.messageId ?? null,
    next,
    prev,
    clear: useCallback(() => { setQuery(""); setCurrentIndex(0); }, []),
  };
}
