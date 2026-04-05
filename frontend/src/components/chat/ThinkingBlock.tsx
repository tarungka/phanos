import { useState, useEffect, useRef } from "react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Brain, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

type Props = {
  content: string;
  isThinking: boolean;
};

export function ThinkingBlock({ content, isThinking }: Props) {
  const [open, setOpen] = useState(true);
  const [elapsed, setElapsed] = useState(0);
  const startTime = useRef(Date.now());

  useEffect(() => {
    if (!isThinking && content) {
      setOpen(false);
    }
  }, [isThinking, content]);

  useEffect(() => {
    if (!isThinking) return;
    startTime.current = Date.now();
    const interval = setInterval(() => {
      setElapsed(Math.floor((Date.now() - startTime.current) / 1000));
    }, 1000);
    return () => clearInterval(interval);
  }, [isThinking]);

  const headerText = isThinking
    ? `Thinking... (${elapsed}s)`
    : `Thought for ${elapsed}s`;

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="mb-3 w-full">
      <CollapsibleTrigger className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-xs text-muted-foreground transition-colors hover:bg-muted/50">
        <ChevronRight
          className={cn(
            "h-3 w-3 shrink-0 transition-transform duration-200",
            open && "rotate-90"
          )}
        />
        <Brain className={cn("h-3.5 w-3.5 shrink-0", isThinking ? "text-brand animate-thinking-pulse" : "text-muted-foreground")} />
        <span className={cn("font-medium", isThinking && "text-foreground")}>{headerText}</span>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="mt-1 rounded-xl border border-border/40 bg-muted/30 px-4 py-3">
          <div className="max-h-80 overflow-y-auto">
            <p className="whitespace-pre-wrap text-xs leading-relaxed text-muted-foreground/80 italic">
              {content}
              {isThinking && (
                <span className="ml-1 inline-block h-3 w-[2px] animate-pulse rounded-full bg-brand" />
              )}
            </p>
          </div>
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
