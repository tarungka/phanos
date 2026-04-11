// frontend/src/components/layout/ResizableSplit.tsx
import { useCallback, useEffect, useRef, useState } from "react";

type Props = {
  top: React.ReactNode | null;
  bottom: React.ReactNode;
  storageKey?: string;
  minTop?: number;
  maxTopFraction?: number;
};

export function ResizableSplit({
  top,
  bottom,
  storageKey = "phanos.browserPanel.height",
  minTop = 180,
  maxTopFraction = 0.8,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [topHeight, setTopHeight] = useState<number>(() => {
    const saved = typeof window !== "undefined" ? localStorage.getItem(storageKey) : null;
    return saved ? Math.max(minTop, Number(saved)) : 420;
  });
  const draggingRef = useRef(false);

  const clamp = useCallback(
    (value: number) => {
      if (typeof window === "undefined") return value;
      const maxTop = Math.max(minTop, Math.floor(window.innerHeight * maxTopFraction));
      return Math.min(Math.max(value, minTop), maxTop);
    },
    [minTop, maxTopFraction],
  );

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!draggingRef.current || !containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      const next = clamp(e.clientY - rect.top);
      setTopHeight(next);
    };
    const onUp = () => {
      if (draggingRef.current) {
        draggingRef.current = false;
        document.body.style.cursor = "";
        try {
          localStorage.setItem(storageKey, String(topHeight));
        } catch {}
      }
    };
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [clamp, storageKey, topHeight]);

  const startDrag = (e: React.MouseEvent) => {
    e.preventDefault();
    draggingRef.current = true;
    document.body.style.cursor = "row-resize";
  };

  if (!top) {
    return <div className="flex h-full min-h-0 flex-col">{bottom}</div>;
  }

  return (
    <div ref={containerRef} className="flex h-full min-h-0 flex-col">
      <div
        className="shrink-0 overflow-hidden border-b border-border/50"
        style={{ height: topHeight }}
      >
        {top}
      </div>
      <div
        onMouseDown={startDrag}
        className="h-1 shrink-0 cursor-row-resize bg-border/50 hover:bg-brand/60 transition-colors"
        role="separator"
        aria-orientation="horizontal"
      />
      <div className="flex min-h-0 flex-1 flex-col">{bottom}</div>
    </div>
  );
}
