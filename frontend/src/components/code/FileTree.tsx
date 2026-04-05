import { useState } from "react";
import { ChevronRight, File, Folder, FolderOpen } from "lucide-react";
import { cn } from "@/lib/utils";

type TreeNode = {
  name: string;
  isDir: boolean;
  children?: TreeNode[];
};

function parseDirectoryListing(text: string): TreeNode[] {
  const lines = text.split("\n").filter((l) => l.trim());
  const nodes: TreeNode[] = [];

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("total ")) continue;

    const isDir = trimmed.startsWith("d") || trimmed.endsWith("/");
    const parts = trimmed.split(/\s+/);
    const name = parts[parts.length - 1].replace(/\/$/, "");

    if (name === "." || name === "..") continue;
    nodes.push({ name, isDir, children: isDir ? [] : undefined });
  }

  if (nodes.length === 0) {
    for (const line of lines) {
      const name = line.trim();
      if (!name) continue;
      const isDir = name.endsWith("/");
      nodes.push({
        name: name.replace(/\/$/, ""),
        isDir,
        children: isDir ? [] : undefined,
      });
    }
  }

  return nodes.sort((a, b) => {
    if (a.isDir && !b.isDir) return -1;
    if (!a.isDir && b.isDir) return 1;
    return a.name.localeCompare(b.name);
  });
}

function TreeItem({ node, depth = 0 }: { node: TreeNode; depth?: number }) {
  const [expanded, setExpanded] = useState(false);

  return (
    <div>
      <div
        className={cn(
          "flex cursor-default items-center gap-1 rounded-sm px-2 py-1 text-sm hover:bg-muted/50",
          node.isDir && "cursor-pointer"
        )}
        style={{ paddingLeft: depth * 16 + 8 }}
        onClick={() => node.isDir && setExpanded(!expanded)}
      >
        {node.isDir && (
          <ChevronRight
            className={cn(
              "h-3 w-3 shrink-0 text-muted-foreground transition-transform",
              expanded && "rotate-90"
            )}
          />
        )}
        {node.isDir ? (
          expanded ? (
            <FolderOpen className="h-4 w-4 shrink-0 text-blue-500" />
          ) : (
            <Folder className="h-4 w-4 shrink-0 text-blue-500" />
          )
        ) : (
          <File className="ml-3 h-4 w-4 shrink-0 text-muted-foreground" />
        )}
        <span className="truncate">{node.name}</span>
      </div>
      {expanded && node.children?.map((child) => (
        <TreeItem key={child.name} node={child} depth={depth + 1} />
      ))}
    </div>
  );
}

type Props = {
  content: string;
};

export function FileTree({ content }: Props) {
  const nodes = parseDirectoryListing(content);

  return (
    <div className="rounded-md border bg-card p-2">
      {nodes.map((node) => (
        <TreeItem key={node.name} node={node} />
      ))}
    </div>
  );
}
