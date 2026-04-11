import { Textarea } from "@/components/ui/textarea";

type Props = {
  label: string;
  hint?: string;
  value: string;
  rows?: number;
  onChange: (v: string) => void;
};

export function TextareaField({ label, hint, value, rows = 8, onChange }: Props) {
  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <Textarea value={value} rows={rows} onChange={(e) => onChange(e.target.value)} />
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
