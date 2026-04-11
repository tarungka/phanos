import { useState, useRef, useEffect, useCallback } from "react";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Globe, ChevronLeft, ChevronRight, Loader2, Brain, Terminal, Mouse, MonitorPlay } from "lucide-react";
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
  liveFrame?: string;
  onBrowserInput?: (event: Record<string, unknown>) => void;
};

export function BrowserCard({ screenshots, isBrowsing, logs, liveFrame, onBrowserInput }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const logEndRef = useRef<HTMLDivElement>(null);
  const [userControl, setUserControl] = useState(false);
  const [showLogs, setShowLogs] = useState(true);
  const [showThinking, setShowThinking] = useState(false);
  const [viewIndex, setViewIndex] = useState(-1);

  const BROWSER_WIDTH = 1280;
  const BROWSER_HEIGHT = 720;

  // Draw live frame to canvas
  useEffect(() => {
    if (!liveFrame || !canvasRef.current) return;
    const canvas = canvasRef.current;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const img = new Image();
    img.onload = () => {
      canvas.width = BROWSER_WIDTH;
      canvas.height = BROWSER_HEIGHT;
      ctx.drawImage(img, 0, 0, BROWSER_WIDTH, BROWSER_HEIGHT);
    };
    img.src = `data:image/jpeg;base64,${liveFrame}`;
  }, [liveFrame]);

  // Auto-scroll logs
  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs?.length]);

  // Auto-collapse logs when done
  useEffect(() => {
    if (!isBrowsing) setShowLogs(false);
  }, [isBrowsing]);

  // Map canvas coordinates to browser coordinates
  const mapCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return null;
    return {
      x: Math.round((e.clientX - rect.left) * (BROWSER_WIDTH / rect.width)),
      y: Math.round((e.clientY - rect.top) * (BROWSER_HEIGHT / rect.height)),
    };
  }, []);

  const handleCanvasClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl || !onBrowserInput) return;
    const coords = mapCoords(e);
    if (coords) {
      // Send mouse move first — many elements need hover before click registers
      onBrowserInput({ type: "browser_mouse_move", ...coords });
      onBrowserInput({ type: "browser_click", ...coords });
    }
    canvasRef.current?.focus();
  }, [userControl, onBrowserInput, mapCoords]);

  // Throttled mouse move for hover events
  const lastMoveRef = useRef(0);
  const handleCanvasMouseMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl || !onBrowserInput) return;
    const now = Date.now();
    if (now - lastMoveRef.current < 80) return;
    lastMoveRef.current = now;
    const coords = mapCoords(e);
    if (coords) onBrowserInput({ type: "browser_mouse_move", ...coords });
  }, [userControl, onBrowserInput, mapCoords]);

  const handleCanvasScroll = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!userControl || !onBrowserInput) return;
    const coords = mapCoords(e as unknown as React.MouseEvent<HTMLCanvasElement>);
    if (coords) onBrowserInput({ type: "browser_scroll", ...coords, deltaY: e.deltaY });
  }, [userControl, onBrowserInput, mapCoords]);

  const handleKeyDown = useCallback((e: React.KeyboardEvent) => {
    if (!userControl || !onBrowserInput) return;
    e.preventDefault();
    if (e.key.length === 1) {
      onBrowserInput({ type: "browser_type", text: e.key });
    } else {
      onBrowserInput({ type: "browser_key", key: e.key });
    }
  }, [userControl, onBrowserInput]);

  const toggleControl = () => {
    setUserControl(!userControl);
    if (!userControl) canvasRef.current?.focus();
  };

  const hasLiveView = !!liveFrame;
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
          {isBrowsing ? "Live Browser" : "Browser session"}
        </span>

        {isBrowsing && onBrowserInput && (
          <Button
            size="sm"
            variant={userControl ? "default" : "outline"}
            className={cn("h-7 gap-1 text-xs", userControl && "bg-brand text-brand-foreground hover:bg-brand/90")}
            onClick={toggleControl}
          >
            <Mouse className="h-3 w-3" />
            {userControl ? "Release" : "Take Control"}
          </Button>
        )}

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

      {/* Live browser viewport (canvas) or screenshot fallback */}
      <div className="relative bg-black">
        {hasLiveView ? (
          <canvas
            ref={canvasRef}
            tabIndex={0}
            onClick={handleCanvasClick}
            onMouseMove={handleCanvasMouseMove}
            onWheel={handleCanvasScroll}
            onKeyDown={handleKeyDown}
            className={cn(
              "w-full outline-none",
              userControl ? "cursor-default" : "cursor-default"
            )}
            style={{ maxHeight: "500px", aspectRatio: "1280/720" }}
          />
        ) : currentScreenshot?.image ? (
          <img
            src={currentScreenshot.image}
            alt={`Step ${currentScreenshot.step}`}
            className="w-full"
            style={{ maxHeight: "450px", objectFit: "contain" }}
          />
        ) : (
          <div className="flex h-40 items-center justify-center text-sm text-muted-foreground">
            <MonitorPlay className="mr-2 h-5 w-5" />
            Waiting for browser...
          </div>
        )}

        {userControl && (
          <div className="absolute top-2 right-2">
            <Badge className="bg-brand text-brand-foreground text-xs animate-pulse">
              User Control Active
            </Badge>
          </div>
        )}

        {isBrowsing && !userControl && hasLiveView && (
          <div className="absolute bottom-0 left-0 right-0 h-1 overflow-hidden bg-brand/10">
            <div className="h-full w-1/3 rounded-full bg-brand/60" style={{ animation: "slide-right 1.5s ease-in-out infinite" }} />
          </div>
        )}
      </div>

      {/* Step info + thinking — only shown when NOT live streaming (review mode) */}
      {currentScreenshot && !(hasLiveView && isBrowsing) && (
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
