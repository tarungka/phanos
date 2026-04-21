import type { VoiceStatus } from "@/hooks/useVoiceRoom";
import { Mic, MicOff, Loader2, AlertCircle, Volume2 } from "lucide-react";
import { cn } from "@/lib/utils";

interface VoiceModeBannerProps {
  status: VoiceStatus;
  error: string | null;
  onDisable: () => void;
}

export function VoiceModeBanner({ status, error, onDisable }: VoiceModeBannerProps) {
  let icon, label, color;
  switch (status) {
    case "connecting":
      icon = <Loader2 className="h-4 w-4 animate-spin" />;
      label = "Connecting voice…";
      color = "text-muted-foreground";
      break;
    case "active":
      icon = <Mic className="h-4 w-4" />;
      label = "Listening — talk to Phanos";
      color = "text-brand";
      break;
    case "agent-speaking":
      icon = <Volume2 className="h-4 w-4" />;
      label = "Phanos is speaking…";
      color = "text-brand";
      break;
    case "error":
      icon = <AlertCircle className="h-4 w-4" />;
      label = error ?? "Voice mode error";
      color = "text-destructive";
      break;
    default:
      icon = <MicOff className="h-4 w-4" />;
      label = "Voice off";
      color = "text-muted-foreground";
  }

  return (
    <div className="flex items-center justify-between border-b border-border/60 bg-muted/30 px-6 py-2">
      <div className={cn("flex items-center gap-2 text-sm", color)}>
        {icon}
        <span>{label}</span>
      </div>
      <button
        className="text-xs text-muted-foreground hover:text-foreground"
        onClick={onDisable}
      >
        Stop voice
      </button>
    </div>
  );
}
