import { useState, useEffect } from "react";
import { useChat } from "@/hooks/useChat";
import { useVoiceRoom } from "@/hooks/useVoiceRoom";
import { MessageList } from "./MessageList";
import { ChatInput } from "./ChatInput";
import { ContextBar } from "./ContextBar";
import { ApprovalDialog } from "./ApprovalDialog";
import { VoiceModeBanner } from "./VoiceModeBanner";
import { Sidebar } from "@/components/Sidebar";
import { SearchBar } from "./SearchBar";
import { TimelinePanel } from "./TimelinePanel";
import { BrowserPanel } from "./BrowserPanel";
import { ResizableSplit } from "@/components/layout/ResizableSplit";
import { useSearch } from "@/hooks/useSearch";
import { useTimeline } from "@/hooks/useTimeline";
import { Button } from "@/components/ui/button";
import { Moon, Sun, PanelLeft, PanelRight, Brain, Sparkles, Link, Check, Mic, Settings as SettingsIcon } from "lucide-react";
import { useTheme } from "next-themes";
import { cn } from "@/lib/utils";

export function ChatView() {
  const { messages, sendMessage, stopMessage, clearChat, requestTools, status, isStreaming, tools, thinkingEnabled, setThinkingEnabled, tokenUsage, sessionId, sessionList, loadSession, newSession, deleteSession, pendingApproval, respondToApproval, sendBrowserInput, timelineSummaries, livePanel, closeBrowserPanel, resumeBrowserPanel } = useChat();
  const { theme, setTheme } = useTheme();
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [timelineOpen, setTimelineOpen] = useState(false);
  const [scrollToMessageId, setScrollToMessageId] = useState<string | null>(null);
  const searchState = useSearch(messages);
  const timeline = useTimeline(messages, timelineSummaries);
  const [linkCopied, setLinkCopied] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const voiceState = useVoiceRoom(sessionId, voiceEnabled);

  // Sync session ID to URL hash for shareability
  useEffect(() => {
    if (sessionId) {
      const newHash = `#/chat/${sessionId}`;
      if (window.location.hash !== newHash) {
        window.history.replaceState(null, "", newHash);
      }
    }
  }, [sessionId]);

  // On mount, load session from URL hash if present
  useEffect(() => {
    const hash = window.location.hash;
    const match = hash.match(/^#\/chat\/(.+)$/);
    if (match && match[1] && status === "connected") {
      loadSession(match[1]);
    }
  }, [status]); // eslint-disable-line react-hooks/exhaustive-deps

  const copyShareLink = () => {
    if (!sessionId) return;
    const url = `${window.location.origin}/#/chat/${sessionId}`;
    navigator.clipboard.writeText(url).then(() => {
      setLinkCopied(true);
      setTimeout(() => setLinkCopied(false), 2000);
    });
  };

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.ctrlKey && e.key === "f") {
        e.preventDefault();
        setSearchOpen(true);
      }
      if (e.ctrlKey && e.key === "l") {
        e.preventDefault();
        clearChat();
      }
      if (e.ctrlKey && e.key === "n") {
        e.preventDefault();
        newSession();
      }
      if (e.ctrlKey && e.key === "t") {
        e.preventDefault();
        setTimelineOpen((prev) => !prev);
      }
      if (e.key === "Escape") {
        if (searchOpen) {
          setSearchOpen(false);
          searchState.clear();
        } else if (timelineOpen) {
          setTimelineOpen(false);
        } else if (sidebarOpen) {
          setSidebarOpen(false);
        }
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [searchOpen, sidebarOpen, timelineOpen, clearChat, newSession, searchState]);

  return (
    <div className="flex h-screen bg-background">
      {sidebarOpen && (
        <Sidebar
          tools={tools}
          onRequestTools={requestTools}
          onClear={clearChat}
          onClose={() => setSidebarOpen(false)}
          sessions={sessionList}
          currentSessionId={sessionId}
          onLoadSession={loadSession}
          onNewSession={newSession}
          onDeleteSession={deleteSession}
        />
      )}
      <div className="flex flex-1 flex-col">
        <header className="flex items-center justify-between border-b px-6 py-3">
          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => setSidebarOpen(!sidebarOpen)}
            >
              <PanelLeft className="h-4 w-4" />
            </Button>
            <Sparkles className="h-4 w-4 text-brand" />
            <h1 className="text-lg font-semibold tracking-tight">Phanos</h1>
            {sessionId && (
              <Button
                variant="ghost"
                size="icon"
                className="h-7 w-7"
                onClick={copyShareLink}
                title="Copy conversation link"
              >
                {linkCopied ? (
                  <Check className="h-3.5 w-3.5 text-green-500" />
                ) : (
                  <Link className="h-3.5 w-3.5 text-muted-foreground" />
                )}
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <a href="#/settings" className="rounded p-1.5 hover:bg-muted" title="Settings">
              <SettingsIcon className="h-4 w-4" />
            </a>
            <Button
              variant={thinkingEnabled ? "default" : "ghost"}
              size="icon"
              className={cn("h-8 w-8", thinkingEnabled && "bg-brand text-brand-foreground hover:bg-brand/90")}
              onClick={() => setThinkingEnabled(!thinkingEnabled)}
              title={thinkingEnabled ? "Thinking enabled" : "Thinking disabled"}
            >
              <Brain className="h-4 w-4" />
            </Button>
            <Button
              variant={voiceEnabled ? "default" : "ghost"}
              size="icon"
              className={cn("h-8 w-8", voiceEnabled && "bg-brand text-brand-foreground hover:bg-brand/90")}
              onClick={() => {
                if (!sessionId) {
                  newSession();
                }
                setVoiceEnabled((v) => !v);
              }}
              title={voiceEnabled ? "Voice mode on" : "Voice mode off"}
            >
              <Mic className="h-4 w-4" />
            </Button>
            <Button
              variant={timelineOpen ? "default" : "ghost"}
              size="icon"
              className={cn("h-8 w-8", timelineOpen && "bg-brand text-brand-foreground hover:bg-brand/90")}
              onClick={() => setTimelineOpen(!timelineOpen)}
              title="Timeline (Ctrl+T)"
            >
              <PanelRight className="h-4 w-4" />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8"
              onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
            >
              <Sun className="h-4 w-4 rotate-0 scale-100 transition-all dark:-rotate-90 dark:scale-0" />
              <Moon className="absolute h-4 w-4 rotate-90 scale-0 transition-all dark:rotate-0 dark:scale-100" />
            </Button>
            <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <div className={cn(
                "h-2 w-2 rounded-full",
                status === "connected" ? "bg-green-500" : "bg-yellow-500 animate-pulse"
              )} />
              <span className="capitalize">{status}</span>
            </div>
          </div>
        </header>

        <ContextBar usage={tokenUsage} />

        {voiceEnabled && (
          <VoiceModeBanner
            status={voiceState.status}
            error={voiceState.error}
            onDisable={() => setVoiceEnabled(false)}
          />
        )}

        {searchOpen && (
          <SearchBar
            query={searchState.query}
            onSearch={searchState.search}
            onClose={() => { setSearchOpen(false); searchState.clear(); }}
            matchCount={searchState.matchCount}
            currentMatch={searchState.currentIndex}
            onNext={searchState.next}
            onPrev={searchState.prev}
          />
        )}

        <ResizableSplit
          top={livePanel ? (
            <BrowserPanel
              sessionId={livePanel.sessionId}
              liveFrame={livePanel.frame}
              logs={livePanel.logs}
              isBusy={livePanel.isBusy}
              url={livePanel.url}
              awaiting={livePanel.awaiting}
              onBrowserInput={sendBrowserInput}
              onClose={closeBrowserPanel}
              onResume={resumeBrowserPanel}
            />
          ) : null}
          bottom={
            <>
              <MessageList
                messages={messages}
                searchQuery={searchOpen ? searchState.query : ""}
                highlightMessageId={scrollToMessageId || searchState.currentMatchMessageId}
                onSend={sendMessage}
              />

              {pendingApproval && (
                <ApprovalDialog
                  name={pendingApproval.name}
                  arguments={pendingApproval.arguments}
                  onApprove={() => respondToApproval(true)}
                  onDeny={() => respondToApproval(false)}
                />
              )}

              <ChatInput
                onSend={sendMessage}
                onStop={stopMessage}
                isStreaming={isStreaming}
                disabled={status !== "connected" || !!pendingApproval}
              />
            </>
          }
        />
      </div>
      {timelineOpen && (
        <TimelinePanel
          events={timeline.events}
          onClose={() => setTimelineOpen(false)}
          onScrollToMessage={(messageId) => {
            setScrollToMessageId(messageId);
            setTimeout(() => setScrollToMessageId(null), 1000);
          }}
        />
      )}
    </div>
  );
}
