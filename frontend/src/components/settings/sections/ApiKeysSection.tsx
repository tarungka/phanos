import { useState } from "react";
import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { SecretField } from "../fields/SecretField";
import { TextField } from "../fields/TextField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

async function testConn(provider: string) {
  const r = await fetch("/api/settings/test-connection", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ provider }),
  });
  return r.json() as Promise<{ ok: boolean; error: string | null }>;
}

export function ApiKeysSection({ state, patch }: Props) {
  const [status, setStatus] = useState<Record<string, string>>({});

  const setKey = (which: "openai" | "anthropic" | "gemini", value: string) => {
    // sending raw string via patch — backend differentiates raw vs masked object
    patch({ api_keys: { ...state.api_keys, [which]: value as any } });
  };

  const check = async (p: string) => {
    setStatus((s) => ({ ...s, [p]: "checking…" }));
    const res = await testConn(p);
    setStatus((s) => ({ ...s, [p]: res.ok ? "✓ connected" : `✗ ${res.error}` }));
  };

  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">API Keys</h2>
        <p className="text-xs text-muted-foreground">Stored in data/settings.json. Local only.</p>
      </div>

      {(["openai", "anthropic", "gemini"] as const).map((p) => (
        <div key={p} className="space-y-2">
          <SecretField
            label={`${p[0].toUpperCase() + p.slice(1)} API key`}
            preview={state.api_keys[p].preview}
            isSet={state.api_keys[p].set}
            onChange={(v) => setKey(p, v)}
            onClear={() => setKey(p, "")}
          />
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => check(p)}>Test connection</Button>
            {status[p] && <span className="text-xs text-muted-foreground">{status[p]}</span>}
          </div>
        </div>
      ))}

      <TextField
        label="Ollama base URL"
        value={state.api_keys.ollama_url}
        placeholder="http://localhost:11434/v1"
        onChange={(v) => patch({ api_keys: { ...state.api_keys, ollama_url: v } })}
      />
      <div className="flex items-center gap-2">
        <Button size="sm" variant="outline" onClick={() => check("ollama")}>Test Ollama</Button>
        {status.ollama && <span className="text-xs text-muted-foreground">{status.ollama}</span>}
      </div>
    </Card>
  );
}
