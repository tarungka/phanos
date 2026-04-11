import { useCallback, useEffect, useRef, useState } from "react";

export type SettingsState = {
  chat: {
    provider: string;
    model: string;
    custom_model: string;
    temperature: number;
    top_p: number;
    max_tokens: number;
    num_ctx: number;
    system_prompt: string;
    thinking_enabled: boolean;
  };
  agent: { max_tool_iterations: number; compaction_threshold: number };
  browser: {
    provider: string;
    model: string;
    headless: boolean;
    max_actions_per_step: number;
    max_steps: number;
  };
  mcp: { enabled: string[] };
  api_keys: {
    openai: { set: boolean; preview: string };
    anthropic: { set: boolean; preview: string };
    gemini: { set: boolean; preview: string };
    ollama_url: string;
  };
  active_preset: string;
};

export function useSettings() {
  const [state, setState] = useState<SettingsState | null>(null);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const originalRef = useRef<SettingsState | null>(null);

  const load = useCallback(async () => {
    const r = await fetch("/api/settings");
    const data = await r.json();
    setState(data);
    originalRef.current = JSON.parse(JSON.stringify(data));
    setDirty(false);
  }, []);

  useEffect(() => { void load(); }, [load]);

  const patch = useCallback((p: Partial<SettingsState>) => {
    setState((prev) => {
      if (!prev) return prev;
      const next = { ...prev, ...p };
      for (const key of Object.keys(p) as (keyof SettingsState)[]) {
        const v = p[key];
        if (v && typeof v === "object" && !Array.isArray(v)) {
          (next as any)[key] = { ...(prev as any)[key], ...v };
        }
      }
      return next;
    });
    setDirty(true);
  }, []);

  const save = useCallback(async () => {
    if (!state) return;
    setSaving(true);
    try {
      const r = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(state),
      });
      const data = await r.json();
      setState(data);
      originalRef.current = JSON.parse(JSON.stringify(data));
      setDirty(false);
    } finally {
      setSaving(false);
    }
  }, [state]);

  const reset = useCallback(() => {
    if (originalRef.current) {
      setState(JSON.parse(JSON.stringify(originalRef.current)));
      setDirty(false);
    }
  }, []);

  return { state, dirty, saving, patch, save, reset, reload: load };
}
