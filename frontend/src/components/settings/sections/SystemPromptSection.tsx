import { Card } from "@/components/ui/card";
import { TextareaField } from "../fields/TextareaField";
import { ToggleField } from "../fields/ToggleField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function SystemPromptSection({ state, patch }: Props) {
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">System Prompt</h2>
        <p className="text-xs text-muted-foreground">The instructions the assistant receives on every turn.</p>
      </div>
      <TextareaField label="Prompt" rows={16} value={state.chat.system_prompt}
        onChange={(v) => patch({ chat: { ...state.chat, system_prompt: v } })}
        hint="This replaces the default Phanos prompt entirely." />
      <ToggleField label="Thinking enabled" value={state.chat.thinking_enabled}
        hint="Show the model's step-by-step reasoning when supported."
        onChange={(v) => patch({ chat: { ...state.chat, thinking_enabled: v } })} />
    </Card>
  );
}
