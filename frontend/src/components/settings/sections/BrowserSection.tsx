import { Card } from "@/components/ui/card";
import { SelectField } from "../fields/SelectField";
import { NumberField } from "../fields/NumberField";
import { ToggleField } from "../fields/ToggleField";
import type { SettingsState } from "@/hooks/useSettings";

type Props = { state: SettingsState; patch: (p: Partial<SettingsState>) => void };

const BROWSER_MODELS = [
  { value: "gpt-4o", label: "gpt-4o" },
  { value: "gpt-4o-mini", label: "gpt-4o-mini" },
];

export function BrowserSection({ state, patch }: Props) {
  const up = (k: string, v: any) => patch({ browser: { ...state.browser, [k]: v } });
  return (
    <Card className="p-6 space-y-5">
      <div>
        <h2 className="text-base font-semibold">Browser Sub-Agent</h2>
        <p className="text-xs text-muted-foreground">The headless browser used for delegated web tasks.</p>
      </div>
      <SelectField label="Model" value={state.browser.model} options={BROWSER_MODELS}
        hint="Runs via OpenAI — structured output is required for reliable tool use."
        onChange={(v) => up("model", v)} />
      <ToggleField label="Headless" value={state.browser.headless}
        hint="Turn off only for debugging."
        onChange={(v) => up("headless", v)} />
      <NumberField label="Max actions per step" value={state.browser.max_actions_per_step} min={1} max={10}
        onChange={(v) => up("max_actions_per_step", v)} />
      <NumberField label="Max steps" value={state.browser.max_steps} min={1} max={100}
        onChange={(v) => up("max_steps", v)} />
    </Card>
  );
}
