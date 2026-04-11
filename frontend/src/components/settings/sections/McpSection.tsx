import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { Switch } from "@/components/ui/switch";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function McpSection({ state, patch }: Props) {
  const [servers, setServers] = useState<{ name: string; enabled: boolean }[]>([]);

  useEffect(() => {
    void fetch("/api/mcp/servers").then(r => r.json()).then(d => setServers(d.servers || []));
  }, []);

  const toggle = (name: string, on: boolean) => {
    const next = on
      ? [...state.mcp.enabled, name]
      : state.mcp.enabled.filter((n) => n !== name);
    patch({ mcp: { enabled: next } });
  };

  return (
    <Card className="p-6 space-y-4">
      <div>
        <h2 className="text-base font-semibold">MCP Servers</h2>
        <p className="text-xs text-muted-foreground">Enable or disable individual tool servers.</p>
      </div>
      <div className="grid grid-cols-2 gap-3">
        {servers.map(({ name }) => (
          <div key={name} className="flex items-center justify-between rounded border px-3 py-2">
            <span className="text-sm font-mono">{name}</span>
            <Switch
              checked={state.mcp.enabled.includes(name)}
              onCheckedChange={(on) => toggle(name, on)}
            />
          </div>
        ))}
      </div>
    </Card>
  );
}
