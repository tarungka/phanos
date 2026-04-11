import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Badge } from "@/components/ui/badge";
import { ScrollArea } from "@/components/ui/scroll-area";
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible";
import { Wrench, Trash2, X, Plus, ChevronDown, MessageSquare, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";

type Session = {
  id: string;
  title: string;
  updated_at: number;
  message_count: number;
};

type Props = {
  tools: string[];
  onRequestTools: () => void;
  onClear: () => void;
  onClose: () => void;
  sessions: Session[];
  currentSessionId: string | null;
  onLoadSession: (id: string) => void;
  onNewSession: () => void;
  onDeleteSession: (id: string) => void;
};

function timeAgo(timestamp: number): string {
  const seconds = Math.floor(Date.now() / 1000 - timestamp);
  if (seconds < 60) return "just now";
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

export function Sidebar({
  tools,
  onRequestTools,
  onClear,
  onClose,
  sessions,
  currentSessionId,
  onLoadSession,
  onNewSession,
  onDeleteSession,
}: Props) {
  const [toolsOpen, setToolsOpen] = useState(false);
  const [hoveredSession, setHoveredSession] = useState<string | null>(null);

  useEffect(() => {
    onRequestTools();
  }, [onRequestTools]);

  const sortedSessions = [...sessions].sort((a, b) => b.updated_at - a.updated_at);

  return (
    <div className="flex h-full w-72 flex-col border-r bg-background animate-slide-in-left">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-3">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-brand" />
          <h2 className="text-sm font-semibold">Conversations</h2>
        </div>
        <Button variant="ghost" size="icon" className="h-7 w-7" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>

      <Separator />

      {/* New conversation button */}
      <div className="px-3 pt-3 pb-2">
        <Button
          variant="outline"
          size="sm"
          className="w-full gap-2 border-brand/20 text-brand hover:bg-brand/5 hover:border-brand/30"
          onClick={onNewSession}
        >
          <Plus className="h-3.5 w-3.5" />
          New conversation
        </Button>
      </div>

      {/* Sessions list */}
      <ScrollArea className="flex-1 px-2">
        {sortedSessions.length === 0 ? (
          <p className="px-2 py-4 text-center text-xs text-muted-foreground">
            No saved conversations
          </p>
        ) : (
          <div className="flex flex-col gap-0.5 pb-2">
            {sortedSessions.map((session) => (
              <div
                key={session.id}
                className={cn(
                  "group relative flex cursor-pointer items-start gap-2 rounded-md px-2 py-2 text-sm transition-colors hover:bg-accent",
                  session.id === currentSessionId
                    ? "bg-brand/10 border-l-2 border-brand text-foreground"
                    : "text-foreground"
                )}
                onClick={() => onLoadSession(session.id)}
                onMouseEnter={() => setHoveredSession(session.id)}
                onMouseLeave={() => setHoveredSession(null)}
              >
                <MessageSquare className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />
                <div className="min-w-0 flex-1">
                  <p className="truncate text-xs font-medium leading-tight">
                    {session.title || "Untitled"}
                  </p>
                  <div className="mt-0.5 flex items-center gap-1.5">
                    <span className="text-xs text-muted-foreground">
                      {timeAgo(session.updated_at)}
                    </span>
                    {session.message_count > 0 && (
                      <Badge
                        variant="secondary"
                        className="h-4 px-1 text-xs leading-none"
                      >
                        {session.message_count}
                      </Badge>
                    )}
                  </div>
                </div>
                {(hoveredSession === session.id || session.id === currentSessionId) && (
                  <Button
                    variant="ghost"
                    size="icon"
                    className="absolute right-1 top-1 h-6 w-6 shrink-0 opacity-0 group-hover:opacity-100 focus:opacity-100"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteSession(session.id);
                    }}
                  >
                    <X className="h-3 w-3" />
                  </Button>
                )}
              </div>
            ))}
          </div>
        )}
      </ScrollArea>

      <Separator />

      {/* MCP Tools (collapsible) */}
      <Collapsible open={toolsOpen} onOpenChange={setToolsOpen}>
        <CollapsibleTrigger className="flex w-full items-center justify-between px-4 py-2.5 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors">
          <span className="flex items-center gap-1.5">
            <Wrench className="h-3 w-3" />
            MCP Tools
            {tools.length > 0 && (
              <Badge variant="secondary" className="h-4 px-1 text-xs leading-none">
                {tools.length}
              </Badge>
            )}
          </span>
          <ChevronDown
            className={`h-3 w-3 transition-transform ${toolsOpen ? "rotate-180" : ""}`}
          />
        </CollapsibleTrigger>
        <CollapsibleContent>
          <div className="px-4 pb-3">
            {tools.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {tools.map((name) => (
                  <Badge key={name} variant="secondary" className="text-xs">
                    {name}
                  </Badge>
                ))}
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">No tools connected</p>
            )}
          </div>
        </CollapsibleContent>
      </Collapsible>

      <Separator />

      {/* Clear button */}
      <div className="p-3">
        <Button
          variant="outline"
          size="sm"
          className="w-full gap-2"
          onClick={onClear}
        >
          <Trash2 className="h-3 w-3" />
          Clear conversation
        </Button>
      </div>
    </div>
  );
}
