import { Switch } from "@/components/ui/switch";

type Props = {
  label: string;
  hint?: string;
  value: boolean;
  onChange: (v: boolean) => void;
};

export function ToggleField({ label, hint, value, onChange }: Props) {
  return (
    <div className="flex items-center justify-between space-x-4">
      <div className="space-y-0.5">
        <label className="text-sm font-medium">{label}</label>
        {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
      </div>
      <Switch checked={value} onCheckedChange={onChange} />
    </div>
  );
}
