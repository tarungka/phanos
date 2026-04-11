import { useEffect, useState } from "react";
import { codeToHtml } from "shiki";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Check, Copy } from "lucide-react";

type Props = {
  code: string;
  language?: string;
  filename?: string;
};

export function CodeBlock({ code, language = "text", filename }: Props) {
  const [html, setHtml] = useState<string>("");
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    codeToHtml(code, {
      lang: language,
      themes: {
        light: "github-light",
        dark: "github-dark",
      },
    })
      .then((result) => {
        if (!cancelled) setHtml(result);
      })
      .catch(() => {
        if (!cancelled) setHtml("");
      });
    return () => {
      cancelled = true;
    };
  }, [code, language]);

  const handleCopy = () => {
    navigator.clipboard.writeText(code);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  return (
    <Card className="my-2 overflow-hidden">
      <CardHeader className="flex flex-row items-center justify-between border-b px-3 py-2">
        <span className="text-xs text-muted-foreground">
          {filename || language}
        </span>
        <Button
          variant="ghost"
          size="icon"
          className="h-6 w-6"
          onClick={handleCopy}
        >
          {copied ? (
            <Check className="h-3 w-3 text-green-500" />
          ) : (
            <Copy className="h-3 w-3" />
          )}
        </Button>
      </CardHeader>
      <CardContent className="p-0">
        {html ? (
          <div
            className="overflow-x-auto text-sm [&_pre]:p-4 [&_code]:font-mono"
            dangerouslySetInnerHTML={{ __html: html }}
          />
        ) : (
          <pre className="overflow-x-auto p-4 text-sm">
            <code>{code}</code>
          </pre>
        )}
      </CardContent>
    </Card>
  );
}
