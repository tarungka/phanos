import { useState, useEffect } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Bot, Brain, ChevronRight, Loader2, Globe, FolderOpen, Brain as BrainIcon, Search, Wrench } from "lucide-react";
import { cn } from "@/lib/utils";

type Step = {
  type: "tool_call";
  name: string;
  arguments: Record<string, unknown>;
  result: string;
};

type Props = {
  task: string;
  tools: string[];
  isWorking: boolean;
  thinking?: string;
  steps?: Step[];
};

function summarizeArgs(args: Record<string, unknown>): string {
  for (const key of ["url", "path", "filename", "query", "name"]) {
    if (typeof args[key] === "string") {
      const val = args[key] as string;
      return val.length > 80 ? val.slice(0, 77) + "..." : val;
    }
  }
  return "";
}

function toolIcon(name: string) {
  if (/fetch|http|url|web/i.test(name)) return Globe;
  if (/file|read|write|dir|list|path/i.test(name)) return FolderOpen;
  if (/search|find|grep/i.test(name)) return Search;
  if (/memory|remember|recall/i.test(name)) return BrainIcon;
  return Wrench;
}

function ToolStep({ step }: { step: Step }) {
  const [expanded, setExpanded] = useState(false);
  const resultStr = String(step.result || "");
  const resultLen = resultStr.length;
  const resultPreview = resultLen > 300 ? resultStr.slice(0, 300) + "..." : resultStr;
  const Icon = toolIcon(step.name);

  return (
    <div className="rounded border border-border/50 bg-card">
      <button
        onClick={() => setExpanded(!expanded)}
        className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-xs hover:bg-muted/50"
      >
        <ChevronRight
          className={cn(
            "h-3 w-3 shrink-0 text-muted-foreground transition-transform",
            expanded && "rotate-90"
          )}
        />
        <Icon className="h-3 w-3 shrink-0 text-muted-foreground" />
        <span className="font-mono font-medium">{step.name}</span>
        <span className="flex-1 truncate text-muted-foreground">
          {summarizeArgs(step.arguments)}
        </span>
        <Badge variant="secondary" className="shrink-0 text-[10px] px-1 py-0">
          {resultLen > 999 ? `${(resultLen / 1000).toFixed(1)}K` : resultLen}
        </Badge>
      </button>
      {expanded && (
        <div className="border-t px-2.5 py-2 space-y-2">
          {Object.keys(step.arguments).length > 0 && (
            <div>
              <p className="text-[10px] font-medium text-muted-foreground mb-1">Arguments</p>
              <pre className="overflow-x-auto rounded bg-muted/50 p-2 text-[11px] text-muted-foreground">
                {JSON.stringify(step.arguments, null, 2)}
              </pre>
            </div>
          )}
          <div>
            <p className="text-[10px] font-medium text-muted-foreground mb-1">Result</p>
            <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-muted/50 p-2 text-[11px] text-muted-foreground">
              {expanded ? resultStr : resultPreview}
            </pre>
          </div>
        </div>
      )}
    </div>
  );
}

export function SubAgentCard({ task, tools, isWorking, thinking, steps }: Props) {
  const [open, setOpen] = useState(true);

  useEffect(() => {
    if (!isWorking && (steps?.length || thinking)) {
      setOpen(false);
    }
  }, [isWorking, steps?.length, thinking]);

  const stepCount = steps?.length || 0;
  const headerText = isWorking
    ? `Sub-agent working${stepCount > 0 ? ` · ${stepCount} tool calls` : ""}...`
    : `Sub-agent completed${stepCount > 0 ? ` · ${stepCount} tool calls` : ""}`;

  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <Card className="overflow-hidden border-brand/20 bg-brand/5">
        {isWorking && (
          <div className="h-0.5 w-full overflow-hidden bg-brand/10">
            <div className="h-full w-1/3 bg-brand/40 rounded-full" style={{ animation: "slide-right 1.5s ease-in-out infinite" }} />
          </div>
        )}
        <CollapsibleTrigger className="flex w-full items-center gap-2 p-3 text-left hover:bg-brand/10">
          <ChevronRight
            className={cn(
              "h-3.5 w-3.5 shrink-0 text-muted-foreground transition-transform",
              open && "rotate-90"
            )}
          />
          {isWorking ? (
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-brand" />
          ) : (
            <Bot className="h-4 w-4 shrink-0 text-brand" />
          )}
          <span className="flex-1 text-sm font-medium truncate">{headerText}</span>
          <div className="flex gap-1">
            {tools.map((t) => (
              <Badge key={t} variant="secondary" className="text-xs">{t}</Badge>
            ))}
          </div>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <CardContent className="max-h-[28rem] overflow-y-auto space-y-3 border-t p-3">
            {/* Task description */}
            <p className="text-xs text-muted-foreground">{task}</p>

            {/* Thinking — full text, scrollable */}
            {thinking && (
              <div className="rounded bg-muted/50 px-3 py-2">
                <div className="mb-1 flex items-center gap-1 text-[10px] font-medium text-muted-foreground">
                  <Brain className="h-3 w-3" />
                  Thinking
                </div>
                <div className="max-h-40 overflow-y-auto">
                  <p className="whitespace-pre-wrap text-xs italic text-muted-foreground leading-relaxed">
                    {thinking}
                    {isWorking && !stepCount && (
                      <span className="ml-1 inline-block h-3 w-0.5 animate-pulse bg-muted-foreground" />
                    )}
                  </p>
                </div>
              </div>
            )}

            {/* Tool call steps — each expandable */}
            {steps && stepCount > 0 && (
              <div className="space-y-1.5">
                {steps.map((step, i) => (
                  <ToolStep key={i} step={step} />
                ))}
              </div>
            )}
          </CardContent>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}
