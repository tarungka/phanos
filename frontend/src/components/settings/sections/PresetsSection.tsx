import { Card } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

const PRESETS: Record<string, Partial<SettingsState["chat"]> & { label: string }> = {
  default: { label: "Default", provider: "ollama", model: "gemma4:26b", temperature: 0.7 },
  fast:    { label: "Fast (Ollama)", provider: "ollama", model: "qwen3:14b", temperature: 0.5 },
  quality: { label: "Quality (Claude)", provider: "anthropic", model: "claude-opus-4-5", temperature: 0.7 },
  cheap:   { label: "Cheap (gpt-4o-mini)", provider: "openai", model: "gpt-4o-mini", temperature: 0.7 },
};

export function PresetsSection({ state, patch }: Props) {
  const apply = (key: string) => {
    const { label, ...values } = PRESETS[key];
    patch({ chat: { ...state.chat, ...values }, active_preset: key });
  };

  return (
    <Card className="p-6 space-y-4">
      <div>
        <h2 className="text-base font-semibold">Presets</h2>
        <p className="text-xs text-muted-foreground">Quick-swap profiles. Click to populate fields; Save still required.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {Object.entries(PRESETS).map(([key, p]) => (
          <Button
            key={key}
            variant={state.active_preset === key ? "default" : "outline"}
            size="sm"
            onClick={() => apply(key)}
          >
            {p.label}
          </Button>
        ))}
      </div>
    </Card>
  );
}
