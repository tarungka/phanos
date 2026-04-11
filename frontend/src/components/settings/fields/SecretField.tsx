import { useState } from "react";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";
import { Eye, EyeOff, X } from "lucide-react";

type Props = {
  label: string;
  hint?: string;
  preview: string;         // masked preview from backend, e.g. "sk-•••••abcd"
  isSet: boolean;
  onChange: (v: string) => void;  // called with the raw new value
  onClear: () => void;
};

export function SecretField({ label, hint, preview, isSet, onChange, onClear }: Props) {
  const [reveal, setReveal] = useState(false);
  const [draft, setDraft] = useState("");

  return (
    <div className="space-y-2">
      <label className="text-sm font-medium">{label}</label>
      <div className="flex items-center gap-2">
        <Input
          type={reveal ? "text" : "password"}
          placeholder={isSet ? preview : "not set"}
          value={draft}
          onChange={(e) => { setDraft(e.target.value); onChange(e.target.value); }}
        />
        <Button type="button" variant="outline" size="icon" onClick={() => setReveal(!reveal)}>
          {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
        </Button>
        {isSet && (
          <Button type="button" variant="outline" size="icon" onClick={onClear}>
            <X className="h-4 w-4" />
          </Button>
        )}
      </div>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}
