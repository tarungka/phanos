import { useEffect, useState } from "react";
import { Card } from "@/components/ui/card";
import { SelectField } from "../fields/SelectField";
import { TextField } from "../fields/TextField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = {
  state: SettingsState;
  patch: (p: Partial<SettingsState>) => void;
};

const PROVIDER_OPTIONS = [
  { value: "ollama", label: "Ollama (local)" },
  { value: "openai", label: "OpenAI" },
  { value: "anthropic", label: "Anthropic" },
  { value: "gemini", label: "Google Gemini" },
];

const STATIC_MODELS: Record<string, { value: string; label: string }[]> = {
  openai: [
    { value: "gpt-4o", label: "gpt-4o" },
    { value: "gpt-4o-mini", label: "gpt-4o-mini" },
    { value: "o1", label: "o1" },
  ],
  anthropic: [
    { value: "claude-opus-4-5", label: "Claude Opus 4.5" },
    { value: "claude-sonnet-4-5", label: "Claude Sonnet 4.5" },
    { value: "claude-haiku-4-5", label: "Claude Haiku 4.5" },
  ],
  gemini: [
    { value: "gemini-2.0-flash", label: "Gemini 2.0 Flash" },
    { value: "gemini-2.0-pro", label: "Gemini 2.0 Pro" },
  ],
};

export function ChatModelSection({ state, patch }: Props) {
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);

  useEffect(() => {
    if (state.chat.provider !== "ollama") return;
    void fetch("/api/models/ollama").then(r => r.json()).then(d => setOllamaModels(d.models || []));
  }, [state.chat.provider, state.api_keys.ollama_url]);

  const modelOptions =
    state.chat.provider === "ollama"
      ? ollamaModels.map(m => ({ value: m, label: m }))
      : STATIC_MODELS[state.chat.provider] || [];

  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Chat Model</h2>
        <p className="text-xs text-muted-foreground">Which model handles your main conversation.</p>
      </div>

      <SelectField
        label="Provider"
        value={state.chat.provider}
        options={PROVIDER_OPTIONS}
        onChange={(v) => patch({ chat: { ...state.chat, provider: v } })}
        hint="Ollama runs locally. Others need API keys."
      />

      {modelOptions.length > 0 && (
        <SelectField
          label="Model"
          value={state.chat.model}
          options={modelOptions}
          onChange={(v) => patch({ chat: { ...state.chat, model: v } })}
          hint={state.chat.provider === "ollama" ? "Auto-discovered from your Ollama instance." : "Pick from curated presets or use Custom below."}
        />
      )}

      <TextField
        label="Custom model ID"
        hint="Overrides the dropdown if set. Useful for experimental models."
        value={state.chat.custom_model}
        placeholder="e.g. llama3.3:70b"
        onChange={(v) => patch({ chat: { ...state.chat, custom_model: v } })}
      />
    </Card>
  );
}
