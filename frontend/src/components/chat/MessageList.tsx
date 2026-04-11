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
  const isNearBottomRef = useRef(true);

  // Only auto-scroll if user is near the bottom (not scrolled up)
  useEffect(() => {
    if (isNearBottomRef.current) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages]);

  useEffect(() => {
    if (highlightMessageId) {
      highlightRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [highlightMessageId]);

  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    const distFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    isNearBottomRef.current = distFromBottom < 150;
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
          onClick={() => { isNearBottomRef.current = true; bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }}
          className="absolute bottom-4 left-1/2 -translate-x-1/2 flex items-center gap-1.5 rounded-full border bg-background/80 backdrop-blur-sm px-3 py-1.5 text-xs text-muted-foreground shadow-lg animate-scroll-btn-in hover:text-foreground transition-colors"
        >
          <ArrowDown className="h-3 w-3" />
          Scroll to bottom
        </button>
      )}
    </div>
  );
}
