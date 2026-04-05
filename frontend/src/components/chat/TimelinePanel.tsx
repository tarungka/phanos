import { Button } from "@/components/ui/button";
import { Separator } from "@/components/ui/separator";
import { Tooltip, TooltipTrigger, TooltipContent, TooltipProvider } from "@/components/ui/tooltip";
import { X, MessageCircle, Wrench, Bot, Globe, AlertCircle, Archive, Hand, Clock } from "lucide-react";
import { cn } from "@/lib/utils";
import type { TimelineEvent } from "@/hooks/useTimeline";

type Props = {
  events: TimelineEvent[];
  onClose: () => void;
  onScrollToMessage: (messageId: string) => void;
};

const ICON_MAP: Record<string, React.ComponentType<{ className?: string }>> = {
  Hand,
  MessageCircle,
  Wrench,
  Bot,
  Globe,
  AlertCircle,
  Archive,
};

const TYPE_COLORS: Record<TimelineEvent["type"], string> = {
  greeting: "text-green-500",
  query: "text-brand",
  tool_use: "text-orange-500",
  sub_agent: "text-blue-500",
  browsing: "text-cyan-500",
  error: "text-red-500",
  compacted: "text-muted-foreground",
};

export function TimelinePanel({ events, onClose, onScrollToMessage }: Props) {
  return (
    <div className="flex h-full w-72 flex-col border-l bg-background animate-slide-in-right">
      <div className="flex items-center justify-between px-4 py-3">
        <div className="flex items-center gap-2">
          <Clock className="h-4 w-4 text-brand" />
          <h2 className="text-sm font-semibold">Timeline</h2>
        </div>
        <Button variant="ghost" size="icon" className="h-7 w-7" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>

      <Separator />

      <div className="flex-1 overflow-y-auto px-3 py-3">
        {events.length === 0 ? (
          <p className="px-2 py-4 text-center text-xs text-muted-foreground">
            Start a conversation to see the timeline
          </p>
        ) : (
          <TooltipProvider>
            <div className="flex flex-col">
              {events.map((event, index) => {
                const Icon = ICON_MAP[event.icon] || MessageCircle;
                const isLast = index === events.length - 1;

                return (
                  <Tooltip key={event.id}>
                    <TooltipTrigger
                      className="flex items-stretch gap-3 text-left cursor-pointer group"
                      onClick={() => onScrollToMessage(event.messageId)}
                    >
                      {/* Timeline track */}
                      <div className="flex flex-col items-center">
                        <div className={cn(
                          "flex h-7 w-7 shrink-0 items-center justify-center rounded-full border bg-background transition-colors group-hover:border-brand/50",
                          TYPE_COLORS[event.type]
                        )}>
                          <Icon className="h-3.5 w-3.5" />
                        </div>
                        {!isLast && (
                          <div className="w-px flex-1 bg-border min-h-[16px]" />
                        )}
                      </div>

                      {/* Content */}
                      <div className={cn("pb-4 pt-1 min-w-0", isLast && "pb-0")}>
                        <p className="text-xs font-medium leading-tight truncate group-hover:text-brand transition-colors">
                          {event.title}
                        </p>
                        <p className="mt-0.5 text-xs text-muted-foreground capitalize">
                          {event.type.replace("_", " ")}
                        </p>
                      </div>
                    </TooltipTrigger>
                    {event.detail && (
                      <TooltipContent side="left" className="max-w-[250px] whitespace-pre-wrap">
                        {event.detail.length > 200
                          ? event.detail.slice(0, 200) + "..."
                          : event.detail}
                      </TooltipContent>
                    )}
                  </Tooltip>
                );
              })}
            </div>
          </TooltipProvider>
        )}
      </div>
    </div>
  );
}
