import { useState } from "react";
import { User, Sparkles, Copy, Check } from "lucide-react";
import { cn } from "@/lib/utils";
import { ToolCallCard } from "./ToolCallCard";
import { ThinkingBlock } from "./ThinkingBlock";
import { SubAgentCard } from "./SubAgentCard";
import { BrowserCard } from "./BrowserCard";
import type { ChatMessage } from "@/hooks/useChat";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { CodeBlock } from "@/components/code/CodeBlock";

function Avatar({ role }: { role: "user" | "assistant" }) {
  if (role === "user") {
    return (
      <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground">
        <User className="h-3.5 w-3.5" />
      </div>
    );
  }
  return (
    <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand text-brand-foreground">
      <Sparkles className="h-3.5 w-3.5" />
    </div>
  );
}

type Props = {
  message: ChatMessage;
  searchQuery?: string;
  isHighlighted?: boolean;
  onBrowserInput?: (event: Record<string, unknown>) => void;
};

function highlightText(text: string, query: string): React.ReactNode {
  if (!query?.trim()) return text;
  const escaped = query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = text.split(new RegExp(`(${escaped})`, "gi"));
  return parts.map((part, i) =>
    part.toLowerCase() === query.toLowerCase()
      ? <mark key={i} className="bg-yellow-200 dark:bg-yellow-800 rounded-sm px-0.5">{part}</mark>
      : part
  );
}

export function MessageBubble({ message, searchQuery, isHighlighted, onBrowserInput }: Props) {
  const [copied, setCopied] = useState(false);

  if (message.role === "info") {
    return (
      <div className="py-2 text-center text-sm text-muted-foreground">
        {highlightText(message.content ?? "", searchQuery ?? "")}
      </div>
    );
  }

  if (message.role === "error") {
    return (
      <div className="py-2 text-center text-sm text-destructive">
        {highlightText(message.content ?? "", searchQuery ?? "")}
      </div>
    );
  }

  const isUser = message.role === "user";

  const handleCopy = () => {
    if (message.content) {
      navigator.clipboard.writeText(message.content).then(() => {
        setCopied(true);
        setTimeout(() => setCopied(false), 2000);
      });
    }
  };

  return (
    <div className={cn("group animate-message-in", isHighlighted && "ring-2 ring-yellow-400 rounded-2xl")}>
      {/* Sub-agent card */}
      {message.subAgentTask && (
        <div className="mb-2 ml-10">
          <SubAgentCard
            task={message.subAgentTask}
            tools={message.subAgentTools || []}
            isWorking={message.isSubAgentWorking ?? false}
            thinking={message.subAgentThinking}
            steps={message.subAgentSteps}
          />
        </div>
      )}

      {/* Browser card */}
      {(message.browserScreenshots?.length || message.browserLiveFrame) ? (
        <div className="mb-2 ml-10">
          <BrowserCard
            screenshots={message.browserScreenshots || []}
            isBrowsing={message.isBrowsing ?? false}
            logs={message.browserLogs}
            liveFrame={message.browserLiveFrame}
            onBrowserInput={onBrowserInput}
          />
        </div>
      ) : null}

      {/* Thinking block */}
      {message.thinking && (
        <div className="ml-10">
          <ThinkingBlock
            content={message.thinking}
            isThinking={message.isThinking ?? false}
          />
        </div>
      )}

      {/* Tool calls */}
      {message.toolCalls && message.toolCalls.length > 0 && (
        <div className="mb-2 ml-10 space-y-2">
          {message.toolCalls
            .filter((tc) => tc.name !== "delegate")
            .map((tc, i) => (
              <ToolCallCard key={`${tc.name}-${i}`} toolCall={tc} />
            ))}
        </div>
      )}

      {/* Content row with avatar */}
      {message.content && (
        <div className={cn("flex items-end gap-3", isUser ? "flex-row-reverse" : "flex-row")}>
          <Avatar role={isUser ? "user" : "assistant"} />
          <div className="relative max-w-[75%] min-w-0">
            <div
              className={cn(
                "rounded-2xl px-4 py-3 text-sm leading-relaxed",
                isUser
                  ? "bg-brand text-brand-foreground rounded-br-md"
                  : "bg-card border border-border/50 shadow-sm dark:shadow-none rounded-bl-md"
              )}
            >
              {isUser ? (
                <div className="whitespace-pre-wrap break-words">
                  {message.imagePreview && (
                    <img
                      src={message.imagePreview}
                      alt="Attached"
                      className="mb-2 max-h-48 rounded-lg object-contain"
                    />
                  )}
                  {highlightText(message.content ?? "", searchQuery ?? "")}
                </div>
              ) : (
                <div className="prose prose-sm dark:prose-invert max-w-none break-words">
                  <ReactMarkdown
                    remarkPlugins={[remarkGfm]}
                    components={{
                      code({ className, children, ...props }) {
                        const match = /language-(\w+)/.exec(className || "");
                        const codeStr = String(children).replace(/\n$/, "");
                        if (match) {
                          return <CodeBlock code={codeStr} language={match[1]} />;
                        }
                        return (
                          <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-sm" {...props}>
                            {children}
                          </code>
                        );
                      },
                      pre({ children }) {
                        return <>{children}</>;
                      },
                    }}
                  >
                    {message.content}
                  </ReactMarkdown>
                  {message.isStreaming && (
                    <span className="ml-1 inline-block h-4 w-1 animate-pulse bg-brand" />
                  )}
                </div>
              )}
            </div>

            {/* Copy button for assistant messages */}
            {!isUser && (
              <button
                onClick={handleCopy}
                className="absolute -right-8 bottom-1 p-1.5 rounded-md text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100 hover:text-foreground hover:bg-muted"
                aria-label="Copy message"
              >
                {copied ? (
                  <Check className="h-3.5 w-3.5 text-green-500" />
                ) : (
                  <Copy className="h-3.5 w-3.5" />
                )}
              </button>
            )}
          </div>
        </div>
      )}

      {/* Metadata — hidden until hover */}
      {!isUser && (message.tokens || message.responseTime) && (
        <div className="mt-1 pl-10 text-xs text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100">
          {message.tokens && `${message.tokens} tokens`}
          {message.tokens && message.responseTime && " · "}
          {message.responseTime && `${(message.responseTime / 1000).toFixed(1)}s`}
        </div>
      )}
    </div>
  );
}
