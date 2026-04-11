import { useState, useEffect } from "react";
import { ThemeProvider } from "next-themes";
import { ChatView } from "@/components/chat/ChatView";
import { BrowserDebug } from "@/components/BrowserDebug";
import { SettingsPage } from "@/components/settings/SettingsPage";

function App() {
  const [route, setRoute] = useState(window.location.hash);

  useEffect(() => {
    const onHashChange = () => setRoute(window.location.hash);
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  function renderRoute() {
    if (route === "#/browser-debug") return <BrowserDebug />;
    if (route === "#/settings") return <SettingsPage />;
    return <ChatView />;
  }

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      {renderRoute()}
    </ThemeProvider>
  );
}

export default App;
