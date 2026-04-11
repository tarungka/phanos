import { Card } from "@/components/ui/card";
import { NumberField } from "../fields/NumberField";
import { SliderField } from "../fields/SliderField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

export function AgentSection({ state, patch }: Props) {
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Agent Behavior</h2>
        <p className="text-xs text-muted-foreground">How the coordinator delegates and manages context.</p>
      </div>
      <NumberField label="Max tool iterations" value={state.agent.max_tool_iterations} min={1} max={50}
        hint="How many tool-call rounds per message before giving up."
        onChange={(v) => patch({ agent: { ...state.agent, max_tool_iterations: v } })} />
      <SliderField label="Compaction threshold" value={state.agent.compaction_threshold} min={0.3} max={0.95} step={0.05}
        hint="When context usage crosses this, old messages are compacted."
        onChange={(v) => patch({ agent: { ...state.agent, compaction_threshold: v } })} />
    </Card>
  );
}
