import { useState, useRef, useCallback, useEffect } from "react";
import { Button } from "@/components/ui/button";
import { ArrowUp, Paperclip, X, FileText, ImageIcon, Square } from "lucide-react";
import { cn } from "@/lib/utils";

type Props = {
  onSend: (message: string, image?: { name: string; dataUrl: string }) => void;
  onStop?: () => void;
  isStreaming?: boolean;
  disabled?: boolean;
};

export function ChatInput({ onSend, onStop, isStreaming, disabled }: Props) {
  const [value, setValue] = useState("");
  const [attachedFile, setAttachedFile] = useState<{ name: string; content: string; isImage?: boolean; dataUrl?: string } | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const handleSend = useCallback(() => {
    const trimmed = value.trim();
    if ((!trimmed && !attachedFile) || disabled) return;
    if (attachedFile?.isImage && attachedFile.dataUrl) {
      // Send image as multimodal content
      const msg = trimmed || "What's in this image?";
      onSend(msg, { name: attachedFile.name, dataUrl: attachedFile.dataUrl });
    } else if (attachedFile) {
      const msg = `${trimmed || "Summarize this file"}\n\n---\nFile: ${attachedFile.name}\n\`\`\`\n${attachedFile.content}\n\`\`\``;
      onSend(msg);
    } else {
      onSend(trimmed);
    }
    setValue("");
    setAttachedFile(null);
    if (textareaRef.current) {
      textareaRef.current.style.height = "auto";
      textareaRef.current.focus();
    }
  }, [value, disabled, onSend, attachedFile]);

  useEffect(() => {
    if (!disabled) {
      textareaRef.current?.focus();
    }
  }, [disabled]);

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (isStreaming) {
        onStop?.();
      } else {
        handleSend();
      }
    }
  };

  const handleInput = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setValue(e.target.value);
    const el = e.target;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  };

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const isImage = file.type.startsWith("image/");
    if (isImage) {
      const reader = new FileReader();
      reader.onload = () => {
        const dataUrl = reader.result as string;
        setAttachedFile({ name: file.name, content: `[Image: ${file.name}]`, isImage: true, dataUrl });
      };
      reader.readAsDataURL(file);
    } else {
      const reader = new FileReader();
      reader.onload = () => {
        setAttachedFile({ name: file.name, content: reader.result as string });
      };
      reader.readAsText(file);
    }
    e.target.value = "";
  };

  const hasContent = value.trim() || attachedFile;

  return (
    <div className="bg-gradient-to-t from-background via-background to-transparent px-4 pb-4 pt-2">
      <div className="mx-auto max-w-3xl">
        <div
          className={cn(
            "rounded-2xl border border-border/50 bg-card p-2 shadow-lg transition-shadow",
            "focus-within:shadow-brand/10 focus-within:border-brand/30",
            "dark:shadow-none dark:focus-within:border-brand/40"
          )}
        >
          {/* Attached file preview */}
          {attachedFile && (
            <div className="mx-2 mb-2 flex items-center gap-2 rounded-lg border border-brand/20 bg-brand/5 px-3 py-2">
              {attachedFile.isImage
                ? <ImageIcon className="h-4 w-4 shrink-0 text-brand" />
                : <FileText className="h-4 w-4 shrink-0 text-brand" />}
              <span className="flex-1 truncate text-xs font-medium">{attachedFile.name}</span>
              <span className="text-xs text-muted-foreground">
                {attachedFile.isImage
                  ? "image"
                  : attachedFile.content.length > 999
                    ? `${(attachedFile.content.length / 1000).toFixed(1)}K chars`
                    : `${attachedFile.content.length} chars`}
              </span>
              <button
                onClick={() => setAttachedFile(null)}
                className="rounded-full p-0.5 hover:bg-muted"
              >
                <X className="h-3 w-3 text-muted-foreground" />
              </button>
            </div>
          )}

          <div className="flex items-end gap-2">
            {/* File attach button */}
            <Button
              variant="ghost"
              size="icon"
              className="h-9 w-9 shrink-0 rounded-full text-muted-foreground hover:text-foreground"
              onClick={() => fileInputRef.current?.click()}
              disabled={disabled}
              title="Attach a file"
            >
              <Paperclip className="h-4 w-4" />
            </Button>
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              onChange={handleFileSelect}
              accept=".txt,.md,.py,.js,.ts,.tsx,.jsx,.json,.yaml,.yml,.toml,.csv,.xml,.html,.css,.sh,.bash,.go,.rs,.java,.c,.cpp,.h,.rb,.sql,.log,.env,.cfg,.ini,.conf,image/*"
            />

            <textarea
              ref={textareaRef}
              value={value}
              onChange={handleInput}
              onKeyDown={handleKeyDown}
              placeholder={isStreaming ? "Generating… press Stop or Enter to interrupt" : attachedFile ? `Ask about ${attachedFile.name}...` : "Send a message..."}
              disabled={disabled && !isStreaming}
              rows={1}
              className="flex-1 resize-none bg-transparent px-2 py-2 text-sm placeholder:text-muted-foreground focus:outline-none disabled:opacity-50"
            />
            {isStreaming ? (
              <Button
                size="icon"
                onClick={onStop}
                className="h-9 w-9 shrink-0 rounded-full bg-destructive text-destructive-foreground hover:bg-destructive/90 transition-all"
                title="Stop generating"
              >
                <Square className="h-4 w-4 fill-current" />
              </Button>
            ) : (
              <Button
                size="icon"
                onClick={handleSend}
                disabled={disabled || !hasContent}
                className={cn(
                  "h-9 w-9 shrink-0 rounded-full transition-all",
                  hasContent && !disabled ? "bg-brand text-brand-foreground hover:bg-brand/90" : ""
                )}
              >
                <ArrowUp className="h-4 w-4" />
              </Button>
            )}
          </div>
        </div>
        <p className="mt-2 text-center text-[11px] text-muted-foreground/40">
          Enter to send · Shift+Enter for newline · Attach files with <Paperclip className="inline h-3 w-3" />
        </p>
      </div>
    </div>
  );
}
