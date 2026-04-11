import { useState, useRef, useEffect, useCallback } from "react";
import { Button } from "@/components/ui/button";
import { Globe, ArrowLeft } from "lucide-react";

const BROWSER_WIDTH = 1280;
const BROWSER_HEIGHT = 720;

export function BrowserDebug() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const [status, setStatus] = useState<"connecting" | "connected" | "disconnected">("connecting");
  const [urlInput, setUrlInput] = useState("https://www.google.com");

  // Connect WebSocket
  useEffect(() => {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/browser-debug`);
    wsRef.current = ws;

    ws.onopen = () => {
      setStatus("connected");
      setTimeout(() => canvasRef.current?.focus(), 500);
    };
    ws.onclose = () => setStatus("disconnected");

    ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.type === "browser_frame" && canvasRef.current) {
        const ctx = canvasRef.current.getContext("2d");
        if (!ctx) return;
        const img = new Image();
        img.onload = () => {
          canvasRef.current!.width = BROWSER_WIDTH;
          canvasRef.current!.height = BROWSER_HEIGHT;
          ctx.drawImage(img, 0, 0, BROWSER_WIDTH, BROWSER_HEIGHT);
        };
        img.src = `data:image/jpeg;base64,${msg.data}`;
      }
    };

    return () => ws.close();
  }, []);

  const sendInput = useCallback((data: Record<string, unknown>) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(data));
    }
  }, []);

  const mapCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const rect = canvasRef.current?.getBoundingClientRect();
    if (!rect) return null;
    return {
      x: Math.round((e.clientX - rect.left) * (BROWSER_WIDTH / rect.width)),
      y: Math.round((e.clientY - rect.top) * (BROWSER_HEIGHT / rect.height)),
    };
  }, []);

  // Throttled mouse move — only send every 100ms
  const lastMoveRef = useRef(0);
  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const now = Date.now();
    if (now - lastMoveRef.current < 100) return;
    lastMoveRef.current = now;
    const coords = mapCoords(e);
    if (coords) sendInput({ type: "browser_mouse_move", ...coords });
  };

  const handleClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const coords = mapCoords(e);
    if (coords) {
      // Draw click indicator on canvas for debugging
      const ctx = canvasRef.current?.getContext("2d");
      if (ctx) {
        ctx.beginPath();
        ctx.arc(coords.x, coords.y, 8, 0, Math.PI * 2);
        ctx.strokeStyle = "red";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      // Move cursor first, then click — required for many interactive elements
      sendInput({ type: "browser_mouse_move", ...coords });
      sendInput({ type: "browser_click", ...coords });
    }
    canvasRef.current?.focus();
  };

  const handleScroll = (e: React.WheelEvent<HTMLCanvasElement>) => {
    const coords = mapCoords(e as unknown as React.MouseEvent<HTMLCanvasElement>);
    if (coords) sendInput({ type: "browser_scroll", ...coords, deltaY: e.deltaY });
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    e.preventDefault();
    if (e.key.length === 1) {
      sendInput({ type: "browser_type", text: e.key });
    } else {
      sendInput({ type: "browser_key", key: e.key });
    }
  };

  const navigate = () => {
    sendInput({ type: "browser_navigate", url: urlInput });
  };

  return (
    <div className="flex h-screen flex-col bg-background">
      {/* Header */}
      <header className="flex items-center gap-2 border-b px-4 py-2">
        <a href="/" className="rounded p-1 hover:bg-muted">
          <ArrowLeft className="h-4 w-4" />
        </a>
        <Globe className="h-4 w-4 text-brand" />
        <span className="text-sm font-semibold">Browser Debug</span>
        <div className="flex items-center gap-1.5 ml-auto text-xs text-muted-foreground">
          <div className={`h-2 w-2 rounded-full ${status === "connected" ? "bg-green-500" : "bg-yellow-500 animate-pulse"}`} />
          {status}
        </div>
      </header>

      {/* URL bar */}
      <div className="flex items-center gap-2 border-b px-4 py-1.5">
        <input
          value={urlInput}
          onChange={(e) => setUrlInput(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") navigate(); }}
          className="flex-1 rounded bg-muted px-3 py-1 text-xs font-mono outline-none focus:ring-1 focus:ring-brand"
          placeholder="Enter URL..."
        />
        <Button size="sm" variant="outline" className="h-7 text-xs" onClick={navigate}>
          Go
        </Button>
      </div>

      {/* Browser canvas */}
      <div className="flex-1 bg-black flex items-center justify-center overflow-hidden">
        <canvas
          ref={canvasRef}
          tabIndex={0}
          onClick={handleClick}
          onMouseMove={handleMouseMove}
          onWheel={handleScroll}
          onKeyDown={handleKeyDown}
          className="max-w-full max-h-full cursor-default outline-none"
          style={{ aspectRatio: "1280/720", imageRendering: "auto" }}
        />
      </div>
    </div>
  );
}
