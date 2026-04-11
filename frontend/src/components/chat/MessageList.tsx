import { useEffect, useRef, useState } from "react";
import { Sparkles, MessageCircle, Search, BookOpen, ArrowDown } from "lucide-react";
import { MessageBubble } from "./MessageBubble";
import type { ChatMessage } from "@/hooks/useChat";

type Props = {
  messages: ChatMessage[];
  searchQuery?: string;
  highlightMessageId?: string | null;
  onSend?: (message: string) => void;
  onBrowserInput?: (event: Record<string, unknown>) => void;
};

export function MessageList({ messages, searchQuery, highlightMessageId, onSend, onBrowserInput }: Props) {
  const bottomRef = useRef<HTMLDivElement>(null);
  const highlightRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const [showScrollBtn, setShowScrollBtn] = useState(false);
  // True when the user wants the view pinned to the bottom. Once they scroll
  // away (wheel up, touch drag, PageUp, etc.) this flips false and stays false
  // until they manually scroll back to the bottom.
  const stickToBottomRef = useRef(true);

  // Pin to bottom on content change — but instantly, not with smooth animation
  // which would fight the user's scroll attempts during streaming.
  useEffect(() => {
    if (!stickToBottomRef.current) return;
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  useEffect(() => {
    if (highlightMessageId) {
      highlightRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [highlightMessageId]);

  // Any upward user intent unpins the view. We listen on wheel/touch/key so we
  // see intent before the scrollTop actually moves (which avoids races with the
  // programmatic auto-scroll).
  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      if (e.deltaY < 0) stickToBottomRef.current = false;
    };
    let touchStartY = 0;
    const onTouchStart = (e: TouchEvent) => { touchStartY = e.touches[0]?.clientY ?? 0; };
    const onTouchMove = (e: TouchEvent) => {
      const y = e.touches[0]?.clientY ?? 0;
      if (y > touchStartY + 5) stickToBottomRef.current = false;
    };
    const onKey = (e: KeyboardEvent) => {
      if (["ArrowUp", "PageUp", "Home"].includes(e.key)) stickToBottomRef.current = false;
    };
    el.addEventListener("wheel", onWheel, { passive: true });
    el.addEventListener("touchstart", onTouchStart, { passive: true });
    el.addEventListener("touchmove", onTouchMove, { passive: true });
    el.addEventListener("keydown", onKey);
    return () => {
      el.removeEventListener("wheel", onWheel);
      el.removeEventListener("touchstart", onTouchStart);
      el.removeEventListener("touchmove", onTouchMove);
      el.removeEventListener("keydown", onKey);
    };
  }, []);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    // Manually scrolling back to the bottom re-arms auto-pin
    if (distFromBottom < 20) stickToBottomRef.current = true;
    setShowScrollBtn(distFromBottom > 200);
  };

  return (
    <div ref={scrollRef} onScroll={handleScroll} className="relative min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-3xl space-y-6 p-4">
        {messages.length === 0 && (
          <div className="flex h-[60vh] items-center justify-center animate-fade-in">
            <div className="text-center max-w-md">
              <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl bg-brand/10">
                <Sparkles className="h-8 w-8 text-brand" />
              </div>
              <h2 className="text-3xl font-bold tracking-tight bg-gradient-to-r from-brand to-brand/60 bg-clip-text text-transparent">
                Phanos
              </h2>
              <p className="mt-2 text-sm text-muted-foreground">
                Local LLM chatbot powered by Gemma4:26B
              </p>
              <div className="mt-8 flex flex-wrap justify-center gap-2">
                {[
                  { icon: MessageCircle, label: "What can you help me with?" },
                  { icon: Search, label: "Search the web for news" },
                  { icon: BookOpen, label: "Read and summarize a file" },
                ].map((prompt) => (
                  <button
                    key={prompt.label}
                    onClick={() => onSend?.(prompt.label)}
                    className="flex items-center gap-2 rounded-full border border-border/50 bg-card px-4 py-2 text-sm text-muted-foreground shadow-sm transition-all hover:border-brand/30 hover:text-foreground hover:shadow-md"
                  >
                    <prompt.icon className="h-3.5 w-3.5" />
                    {prompt.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
        {messages.map((msg) => (
          <div key={msg.id} ref={msg.id === highlightMessageId ? highlightRef : undefined}>
            <MessageBubble
              message={msg}
              searchQuery={searchQuery}
              isHighlighted={msg.id === highlightMessageId}
              onBrowserInput={onBrowserInput}
            />
          </div>
        ))}
        <div ref={bottomRef} />
      </div>
      {showScrollBtn && (
        <button
          onClick={() => {
            stickToBottomRef.current = true;
            const el = scrollRef.current;
            if (el) el.scrollTop = el.scrollHeight;
          }}
          className="absolute bottom-4 left-1/2 -translate-x-1/2 flex items-center gap-1.5 rounded-full border bg-background/80 backdrop-blur-sm px-3 py-1.5 text-xs text-muted-foreground shadow-lg animate-scroll-btn-in hover:text-foreground transition-colors"
        >
          <ArrowDown className="h-3 w-3" />
          Scroll to bottom
        </button>
      )}
    </div>
  );
}
