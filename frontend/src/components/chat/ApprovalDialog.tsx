import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { ShieldAlert, Check, X } from "lucide-react";

type Props = {
  name: string;
  arguments: Record<string, unknown>;
  onApprove: () => void;
  onDeny: () => void;
};

export function ApprovalDialog({ name, arguments: args, onApprove, onDeny }: Props) {
  return (
    <Card className="mx-auto my-4 max-w-3xl border-yellow-500/50 bg-yellow-500/5">
      <CardHeader className="flex flex-row items-center gap-2 p-4 pb-2">
        <ShieldAlert className="h-5 w-5 text-yellow-500" />
        <div>
          <p className="text-sm font-medium">Tool requires approval</p>
          <p className="text-xs text-muted-foreground">
            <span className="font-mono">{name}</span> wants to modify your system
          </p>
        </div>
      </CardHeader>
      <CardContent className="space-y-3 p-4 pt-0">
        <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">
          {JSON.stringify(args, null, 2)}
        </pre>
        <div className="flex gap-2">
          <Button size="sm" onClick={onApprove} className="gap-1">
            <Check className="h-3 w-3" />
            Approve
          </Button>
          <Button size="sm" variant="outline" onClick={onDeny} className="gap-1">
            <X className="h-3 w-3" />
            Deny
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
