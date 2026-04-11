import { useState, useRef, useEffect } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Globe, ChevronLeft, ChevronRight, Loader2, Brain, Terminal, MonitorPlay } from "lucide-react";
import { cn } from "@/lib/utils";

type Screenshot = {
  image: string;
  action: string;
  thinking: string;
  step: number;
  url: string;
  duration: number;
};

type Props = {
  screenshots: Screenshot[];
  isBrowsing: boolean;
  logs?: Array<{ message: string; level: string }>;
};

export function BrowserCard({ screenshots, isBrowsing, logs }: Props) {
  const logEndRef = useRef<HTMLDivElement>(null);
  const [showLogs, setShowLogs] = useState(true);
  const [showThinking, setShowThinking] = useState(false);
  const [viewIndex, setViewIndex] = useState(-1);

  // Auto-scroll logs
  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs?.length]);

  // Auto-collapse logs when done
  useEffect(() => {
    if (!isBrowsing) setShowLogs(false);
  }, [isBrowsing]);

  const currentScreenshot = screenshots.length > 0
    ? screenshots[viewIndex === -1 ? screenshots.length - 1 : viewIndex]
    : null;

  return (
    <Card className="overflow-hidden border-brand/20 bg-card">
      {/* Header */}
      <div className="flex items-center gap-2 border-b px-3 py-2">
        {isBrowsing ? (
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-brand" />
        ) : (
          <Globe className="h-4 w-4 shrink-0 text-brand" />
        )}
        <span className="flex-1 text-sm font-medium">
          Browser session
        </span>

        {screenshots.length > 0 && (
          <Badge variant="secondary" className="text-xs tabular-nums">
            {screenshots.length} steps
          </Badge>
        )}
      </div>

      {/* URL bar */}
      {currentScreenshot?.url && (
        <div className="flex items-center gap-2 border-b bg-muted/30 px-3 py-1">
          <Globe className="h-3 w-3 shrink-0 text-muted-foreground" />
          <span className="flex-1 truncate text-xs text-muted-foreground font-mono">
            {currentScreenshot.url}
          </span>
        </div>
      )}

      {/* Viewport — screenshot only (live mode is handled by BrowserPanel now) */}
      <div className="relative bg-black">
        {currentScreenshot?.image ? (
          <img
            src={currentScreenshot.image}
            alt={`Step ${currentScreenshot.step}`}
            className="w-full"
            style={{ maxHeight: "450px", objectFit: "contain" }}
          />
        ) : (
          <div className="flex h-40 items-center justify-center text-sm text-muted-foreground">
            <MonitorPlay className="mr-2 h-5 w-5" />
            {isBrowsing ? "Waiting for first screenshot…" : "No screenshots"}
          </div>
        )}
      </div>

      {/* Step info + thinking */}
      {currentScreenshot && (
        <div className="border-t px-3 py-2 space-y-1.5">
          <div className="flex items-center gap-2">
            <p className="flex-1 whitespace-pre-wrap text-xs font-medium">{currentScreenshot.action}</p>
            {currentScreenshot.duration > 0 && (
              <Badge variant="secondary" className="shrink-0 text-[10px]">
                {currentScreenshot.duration.toFixed(1)}s
              </Badge>
            )}
          </div>

          {currentScreenshot.thinking && (
            <div>
              <button
                onClick={() => setShowThinking(!showThinking)}
                className="flex items-center gap-1 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
              >
                <Brain className="h-3 w-3" />
                <span>{showThinking ? "Hide thinking" : "Show thinking"}</span>
              </button>
              {showThinking && (
                <div className="mt-1 rounded border border-border/40 bg-muted/30 px-3 py-2">
                  <p className="whitespace-pre-wrap text-xs text-muted-foreground/80 italic leading-relaxed">
                    {currentScreenshot.thinking}
                  </p>
                </div>
              )}
            </div>
          )}

          {/* Step navigation */}
          {screenshots.length > 1 && (
            <div className="flex items-center justify-center gap-1 pt-1">
              <button
                onClick={() => setViewIndex(Math.max(0, (viewIndex === -1 ? screenshots.length - 1 : viewIndex) - 1))}
                disabled={viewIndex === 0}
                className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-30"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>
              <div className="flex gap-1 overflow-x-auto max-w-[200px] px-1">
                {screenshots.map((_, i) => (
                  <button
                    key={i}
                    onClick={() => setViewIndex(i)}
                    className={cn(
                      "h-2 w-2 shrink-0 rounded-full transition-all",
                      i === (viewIndex === -1 ? screenshots.length - 1 : viewIndex)
                        ? "bg-brand w-4"
                        : "bg-muted-foreground/30 hover:bg-muted-foreground/60"
                    )}
                  />
                ))}
              </div>
              <button
                onClick={() => setViewIndex(-1)}
                disabled={viewIndex === -1}
                className="rounded p-1 text-muted-foreground hover:text-foreground disabled:opacity-30"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </div>
      )}

      {/* Live activity log */}
      {logs && logs.length > 0 && (
        <div className="border-t">
          <button
            onClick={() => setShowLogs(!showLogs)}
            className="flex w-full items-center gap-1.5 px-3 py-1.5 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <Terminal className="h-3 w-3" />
            <span>{showLogs ? "Hide" : "Show"} activity log ({logs.length})</span>
          </button>
          {showLogs && (
            <div className="max-h-40 overflow-y-auto border-t bg-black/50 px-3 py-2 font-mono text-[11px] space-y-0.5">
              {logs.map((log, i) => (
                <div
                  key={i}
                  className={cn(
                    "leading-relaxed",
                    log.level === "error" ? "text-red-400" :
                    log.level === "warning" ? "text-yellow-400" :
                    "text-muted-foreground/70"
                  )}
                >
                  {log.message}
                </div>
              ))}
              <div ref={logEndRef} />
            </div>
          )}
        </div>
      )}
    </Card>
  );
}
