// frontend/src/components/chat/BrowserPanel.tsx
import { useCallback, useEffect, useRef, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { AlertTriangle, Globe, Loader2, Mouse, Play, Terminal, X } from "lucide-react";
import { cn } from "@/lib/utils";

type LogLine = { message: string; level: string };

type AwaitState = { reason: string; originalTask: string };

type Props = {
  sessionId: string;
  liveFrame: string | null;
  logs: LogLine[];
  isBusy: boolean;
  url?: string;
  awaiting?: AwaitState | null;
  onBrowserInput: (event: Record<string, unknown>) => void;
  onClose: () => void;
  onResume?: () => void;
};

const BROWSER_WIDTH = 1280;
const BROWSER_HEIGHT = 720;

export function BrowserPanel({ sessionId, liveFrame, logs, isBusy, url, awaiting, onBrowserInput, onClose, onResume }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const logEndRef = useRef<HTMLDivElement>(null);
  const [userControl, setUserControl] = useState(false);
  const [showLogs, setShowLogs] = useState(false);

  // Paint the latest frame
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

  useEffect(() => {
    logEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [logs.length]);

  // When the agent pauses waiting for the human, auto-enable Take Control so
  // the user can immediately type into the canvas without an extra click.
  useEffect(() => {
    if (awaiting) {
      setUserControl(true);
      setTimeout(() => canvasRef.current?.focus(), 50);
    }
  }, [awaiting]);

  const mapCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return null;
    return {
      x: Math.round((e.clientX - rect.left) * (BROWSER_WIDTH / rect.width)),
      y: Math.round((e.clientY - rect.top) * (BROWSER_HEIGHT / rect.height)),
    };
  }, []);

  const handleClick = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const coords = mapCoords(e);
    if (coords) {
      onBrowserInput({ type: "browser_mouse_move", ...coords });
      onBrowserInput({ type: "browser_click", ...coords });
    }
    canvasRef.current?.focus();
  }, [userControl, mapCoords, onBrowserInput]);

  const lastMoveRef = useRef(0);
  const handleMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const now = Date.now();
    if (now - lastMoveRef.current < 80) return;
    lastMoveRef.current = now;
    const coords = mapCoords(e);
    if (coords) onBrowserInput({ type: "browser_mouse_move", ...coords });
  }, [userControl, mapCoords, onBrowserInput]);

  const handleWheel = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    if (!userControl) return;
    const coords = mapCoords(e as unknown as React.MouseEvent<HTMLCanvasElement>);
    if (coords) onBrowserInput({ type: "browser_scroll", ...coords, deltaY: e.deltaY });
  }, [userControl, mapCoords, onBrowserInput]);

  const handleKey = useCallback((e: React.KeyboardEvent) => {
    if (!userControl) return;
    e.preventDefault();
    if (e.key.length === 1) {
      onBrowserInput({ type: "browser_type", text: e.key });
    } else {
      onBrowserInput({ type: "browser_key", key: e.key });
    }
  }, [userControl, onBrowserInput]);

  return (
    <div className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-card">
      {/* Header */}
      <div className="flex min-w-0 items-center gap-2 border-b px-3 py-2">
        {isBusy ? (
          <Loader2 className="h-4 w-4 shrink-0 animate-spin text-brand" />
        ) : (
          <Globe className="h-4 w-4 shrink-0 text-brand" />
        )}
        <span
          className="min-w-0 flex-1 truncate text-xs font-mono text-muted-foreground"
          title={url || `Session ${sessionId.slice(0, 8)}`}
        >
          {url || `Session ${sessionId.slice(0, 8)}`}
        </span>
        <Button
          size="sm"
          variant={userControl ? "default" : "outline"}
          className={cn("h-7 gap-1 text-xs", userControl && "bg-brand text-brand-foreground hover:bg-brand/90")}
          onClick={() => {
            setUserControl((prev) => {
              const next = !prev;
              if (next) canvasRef.current?.focus();
              return next;
            });
          }}
        >
          <Mouse className="h-3 w-3" />
          {userControl ? "Release" : "Take Control"}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          className="h-7 w-7 p-0"
          onClick={onClose}
          title="Close browser"
        >
          <X className="h-4 w-4" />
        </Button>
      </div>

      {/* Await banner — shown when the agent paused for a human-only step */}
      {awaiting && (
        <div className="flex items-start gap-3 border-b border-amber-500/40 bg-amber-500/10 px-3 py-2.5">
          <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-500" />
          <div className="flex-1 min-w-0">
            <p className="text-xs font-semibold text-amber-500">Agent paused — waiting for you</p>
            <p className="mt-0.5 text-xs text-foreground/90">{awaiting.reason}</p>
            <p className="mt-1 text-[11px] text-muted-foreground">
              Control has been handed over. Complete the step in the browser below, then click Resume.
            </p>
          </div>
          <Button
            size="sm"
            className="h-7 gap-1 bg-amber-500 text-black hover:bg-amber-500/90"
            onClick={onResume}
            disabled={!onResume}
          >
            <Play className="h-3 w-3 fill-current" />
            Resume
          </Button>
        </div>
      )}

      {/* Canvas */}
      <div className="relative flex-1 min-h-0 overflow-hidden bg-black">
        {liveFrame ? (
          <canvas
            ref={canvasRef}
            tabIndex={0}
            onClick={handleClick}
            onMouseMove={handleMove}
            onWheel={handleWheel}
            onKeyDown={handleKey}
            className="h-full w-full object-contain outline-none"
            style={{ cursor: userControl ? "default" : "not-allowed" }}
          />
        ) : (
          <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
            Waiting for browser frame…
          </div>
        )}
        {userControl && (
          <div className="absolute right-2 top-2">
            <Badge className="bg-brand text-brand-foreground text-xs animate-pulse">
              User Control Active
            </Badge>
          </div>
        )}
      </div>

      {/* Activity log */}
      {logs.length > 0 && (
        <div className="shrink-0 border-t">
          <button
            onClick={() => setShowLogs(!showLogs)}
            className="flex w-full items-center gap-1.5 px-3 py-1.5 text-[11px] text-muted-foreground hover:text-foreground transition-colors"
          >
            <Terminal className="h-3 w-3" />
            <span>{showLogs ? "Hide" : "Show"} activity log ({logs.length})</span>
          </button>
          {showLogs && (
            <div className="max-h-32 overflow-y-auto border-t bg-black/50 px-3 py-2 font-mono text-[11px] space-y-0.5">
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
    </div>
  );
}
