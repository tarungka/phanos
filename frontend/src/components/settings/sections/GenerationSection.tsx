import { Card } from "@/components/ui/card";
import { SliderField } from "../fields/SliderField";
import { NumberField } from "../fields/NumberField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function GenerationSection({ state, patch }: Props) {
  const update = (k: string, v: number) => patch({ chat: { ...state.chat, [k]: v } });
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Generation</h2>
        <p className="text-xs text-muted-foreground">Controls how the model samples responses.</p>
      </div>
      <SliderField label="Temperature" value={state.chat.temperature} min={0} max={2} step={0.05}
        hint="Higher = more creative, less focused."
        onChange={(v) => update("temperature", v)} />
      <SliderField label="Top-p" value={state.chat.top_p} min={0} max={1} step={0.05}
        hint="Nucleus sampling cutoff. 1.0 = consider everything."
        onChange={(v) => update("top_p", v)} />
      <NumberField label="Max tokens" value={state.chat.max_tokens} min={256} max={32768} step={256}
        hint="Upper bound on response length."
        onChange={(v) => update("max_tokens", v)} />
      <NumberField label="Context window (num_ctx)" value={state.chat.num_ctx} min={2048} max={131072} step={1024}
        hint="Total tokens the model sees (Ollama only)."
        onChange={(v) => update("num_ctx", v)} />
    </Card>
  );
}
