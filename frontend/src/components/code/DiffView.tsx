import { useState } from "react";
import ReactDiffViewer, { DiffMethod } from "react-diff-viewer-continued";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Columns2, Rows3 } from "lucide-react";

type Props = {
  oldValue: string;
  newValue: string;
  filename?: string;
};

export function DiffView({ oldValue, newValue, filename }: Props) {
  const [splitView, setSplitView] = useState(false);

  return (
    <Card className="my-2 overflow-hidden">
      <CardHeader className="flex flex-row items-center justify-between border-b px-3 py-2">
        <span className="text-xs text-muted-foreground">
          {filename || "diff"}
        </span>
        <Button
          variant="ghost"
          size="icon"
          className="h-6 w-6"
          onClick={() => setSplitView(!splitView)}
          title={splitView ? "Unified view" : "Split view"}
        >
          {splitView ? (
            <Rows3 className="h-3 w-3" />
          ) : (
            <Columns2 className="h-3 w-3" />
          )}
        </Button>
      </CardHeader>
      <CardContent className="p-0 text-sm">
        <ReactDiffViewer
          oldValue={oldValue}
          newValue={newValue}
          splitView={splitView}
          compareMethod={DiffMethod.LINES}
          useDarkTheme={document.documentElement.classList.contains("dark")}
          styles={{
            contentText: { fontFamily: "ui-monospace, monospace", fontSize: "0.8rem" },
          }}
        />
      </CardContent>
    </Card>
  );
}
