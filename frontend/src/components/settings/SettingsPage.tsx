import { useEffect, useState } from "react";
import { ArrowLeft, Save, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { useSettings } from "@/hooks/useSettings";
import { ChatModelSection } from "./sections/ChatModelSection";
import { GenerationSection } from "./sections/GenerationSection";
import { SystemPromptSection } from "./sections/SystemPromptSection";
import { AgentSection } from "./sections/AgentSection";
import { BrowserSection } from "./sections/BrowserSection";
import { McpSection } from "./sections/McpSection";
import { ApiKeysSection } from "./sections/ApiKeysSection";
import { PresetsSection } from "./sections/PresetsSection";

const SECTIONS = [
  { id: "chat-model", label: "Chat Model" },
  { id: "generation", label: "Generation" },
  { id: "system-prompt", label: "System Prompt" },
  { id: "agent", label: "Agent" },
  { id: "browser", label: "Browser" },
  { id: "mcp", label: "MCP Servers" },
  { id: "api-keys", label: "API Keys" },
  { id: "presets", label: "Presets" },
];

export function SettingsPage() {
  const { state, dirty, saving, patch, save, reset } = useSettings();
  const [active, setActive] = useState("chat-model");

  useEffect(() => {
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) setActive(entry.target.id);
        }
      },
      { rootMargin: "-40% 0px -55% 0px" },
    );
    SECTIONS.forEach(({ id }) => {
      const el = document.getElementById(id);
      if (el) observer.observe(el);
    });
    return () => observer.disconnect();
  }, [state]);

  useEffect(() => {
    const beforeUnload = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [dirty]);

  if (!state) return <div className="p-8 text-sm text-muted-foreground">Loading settings…</div>;

  return (
    <div className="flex min-h-screen flex-col bg-background">
      <header className="sticky top-0 z-20 flex items-center gap-3 border-b bg-background/95 px-4 py-3 backdrop-blur">
        <a href="#/" className="rounded p-1 hover:bg-muted">
          <ArrowLeft className="h-4 w-4" />
        </a>
        <h1 className="flex-1 text-sm font-semibold">Settings</h1>
        {dirty && <Badge variant="secondary">Unsaved changes</Badge>}
        <Button variant="outline" size="sm" onClick={reset} disabled={!dirty || saving}>
          <RotateCcw className="mr-1 h-3 w-3" /> Reset
        </Button>
        <Button size="sm" onClick={save} disabled={!dirty || saving}>
          <Save className="mr-1 h-3 w-3" /> {saving ? "Saving…" : "Save"}
        </Button>
      </header>

      <div className="flex flex-1">
        <aside className="hidden w-56 shrink-0 border-r p-4 md:block">
          <nav className="space-y-1">
            {SECTIONS.map(({ id, label }) => (
              <a
                key={id}
                href={`#/settings#${id}`}
                onClick={(e) => {
                  e.preventDefault();
                  document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className={`block rounded px-3 py-1.5 text-sm transition-colors ${
                  active === id ? "bg-muted font-medium text-foreground" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </a>
            ))}
          </nav>
        </aside>

        <main className="flex-1 space-y-8 p-6 max-w-3xl">
          <section id="chat-model"><ChatModelSection state={state} patch={patch} /></section>
          <section id="generation"><GenerationSection state={state} patch={patch} /></section>
          <section id="system-prompt"><SystemPromptSection state={state} patch={patch} /></section>
          <section id="agent"><AgentSection state={state} patch={patch} /></section>
          <section id="browser"><BrowserSection state={state} patch={patch} /></section>
          <section id="mcp"><McpSection state={state} patch={patch} /></section>
          <section id="api-keys"><ApiKeysSection state={state} patch={patch} /></section>
          <section id="presets"><PresetsSection state={state} patch={patch} /></section>
        </main>
      </div>
    </div>
  );
}
