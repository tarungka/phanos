import { useState } from "react";
import { Card, CardContent } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Badge } from "@/components/ui/badge";
import { ChevronRight, Wrench } from "lucide-react";
import { cn } from "@/lib/utils";
import { CodeBlock } from "@/components/code/CodeBlock";
import { FileTree } from "@/components/code/FileTree";
import { DiffView } from "@/components/code/DiffView";
import type { ToolCallData } from "@/hooks/useChat";

type ResultKind = "file-tree" | "code" | "diff" | "text";

const CODE_EXTENSIONS: Record<string, string> = {
  py: "python", js: "javascript", ts: "typescript", tsx: "tsx", jsx: "jsx",
  rs: "rust", go: "go", java: "java", c: "c", cpp: "cpp", h: "c",
  rb: "ruby", sh: "bash", bash: "bash", zsh: "bash", json: "json",
  yaml: "yaml", yml: "yaml", toml: "toml", md: "markdown", html: "html",
  css: "css", sql: "sql", xml: "xml", dockerfile: "dockerfile",
};

function detectResultKind(toolName: string, result: string): ResultKind {
  if (result.includes("---") && result.includes("+++") && result.includes("@@")) {
    return "diff";
  }
  if (/list|directory|ls/i.test(toolName)) {
    return "file-tree";
  }
  if (/read_file|get_file|cat/i.test(toolName)) {
    return "code";
  }
  return "text";
}

function detectLanguage(toolCall: ToolCallData): string {
  const path =
    (toolCall.arguments.path as string) ||
    (toolCall.arguments.filename as string) ||
    "";
  const ext = path.split(".").pop()?.toLowerCase() || "";
  return CODE_EXTENSIONS[ext] || "text";
}

function getFilename(toolCall: ToolCallData): string | undefined {
  const path =
    (toolCall.arguments.path as string) ||
    (toolCall.arguments.filename as string);
  if (!path) return undefined;
  return path.split("/").pop();
}

function CollapsibleText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false);
  const isLong = text.length > 500;
  const display = isLong && !expanded ? text.slice(0, 500) : text;
  const lineCount = text.split("\n").length;

  return (
    <div>
      <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-md bg-muted p-3 text-xs">
        {display}
        {isLong && !expanded && "..."}
      </pre>
      {isLong && (
        <button
          onClick={() => setExpanded(!expanded)}
          className="mt-1 text-xs text-muted-foreground hover:text-foreground"
        >
          {expanded ? "Show less" : `Show more (${lineCount} lines)`}
        </button>
      )}
    </div>
  );
}

type Props = {
  toolCall: ToolCallData;
};

export function ToolCallCard({ toolCall }: Props) {
  const [open, setOpen] = useState(false);

  const kind = detectResultKind(toolCall.name, toolCall.result);

  function renderResult() {
    switch (kind) {
      case "file-tree":
        return <FileTree content={toolCall.result} />;
      case "code":
        return (
          <CodeBlock
            code={toolCall.result}
            language={detectLanguage(toolCall)}
            filename={getFilename(toolCall)}
          />
        );
      case "diff": {
        const lines = toolCall.result.split("\n");
        const oldLines: string[] = [];
        const newLines: string[] = [];
        for (const line of lines) {
          if (line.startsWith("-") && !line.startsWith("---")) {
            oldLines.push(line.slice(1));
          } else if (line.startsWith("+") && !line.startsWith("+++")) {
            newLines.push(line.slice(1));
          } else if (!line.startsWith("@@") && !line.startsWith("---") && !line.startsWith("+++")) {
            oldLines.push(line.startsWith(" ") ? line.slice(1) : line);
            newLines.push(line.startsWith(" ") ? line.slice(1) : line);
          }
        }
        return (
          <DiffView
            oldValue={oldLines.join("\n")}
            newValue={newLines.join("\n")}
            filename={getFilename(toolCall)}
          />
        );
      }
      default:
        return <CollapsibleText text={toolCall.result} />;
    }
  }

  return (
    <Collapsible open={open} onOpenChange={setOpen}>
      <Card className="overflow-hidden border-muted">
        <CollapsibleTrigger className="w-full cursor-pointer p-3 text-left hover:bg-muted/50">
          <div className="flex items-center gap-2 text-sm">
            <ChevronRight
              className={cn(
                "h-4 w-4 shrink-0 text-muted-foreground transition-transform",
                open && "rotate-90"
              )}
            />
            <Wrench className="h-4 w-4 shrink-0 text-muted-foreground" />
            <span className="font-medium">{toolCall.name}</span>
            <Badge variant="secondary" className="ml-auto text-xs">
              tool call
            </Badge>
          </div>
        </CollapsibleTrigger>
        <CollapsibleContent>
          <CardContent className="space-y-3 border-t p-3">
            <div>
              <p className="mb-1 text-xs font-medium text-muted-foreground">Arguments</p>
              <CodeBlock
                code={JSON.stringify(toolCall.arguments, null, 2)}
                language="json"
              />
            </div>
            <div>
              <p className="mb-1 text-xs font-medium text-muted-foreground">Result</p>
              {renderResult()}
            </div>
          </CardContent>
        </CollapsibleContent>
      </Card>
    </Collapsible>
  );
}
