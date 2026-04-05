import { cn } from "@/lib/utils";

type Props = {
  usage: {
    promptTokens: number;
    contextWindow: number;
  } | null;
};

function formatTokens(n: number): string {
  if (n >= 1000) return (n / 1000).toFixed(1) + "K";
  return String(n);
}

export function ContextBar({ usage }: Props) {
  if (!usage) return null;

  const pct = Math.min(100, (usage.promptTokens / usage.contextWindow) * 100);

  return (
    <div className="flex items-center gap-3 border-b px-6 py-1.5">
      <div className="h-2 flex-1 rounded-full bg-muted overflow-hidden">
        <div
          className={cn(
            "h-full rounded-full transition-all duration-500 ease-out",
            pct < 50 ? "bg-gradient-to-r from-green-500 to-green-400"
              : pct < 75 ? "bg-gradient-to-r from-yellow-500 to-yellow-400"
              : "bg-gradient-to-r from-red-500 to-red-400"
          )}
          style={{ width: `${pct}%` }}
        />
      </div>
      <span className="text-xs text-muted-foreground whitespace-nowrap tabular-nums">
        {pct.toFixed(0)}% · {formatTokens(usage.promptTokens)} / {formatTokens(usage.contextWindow)}
      </span>
    </div>
  );
}
