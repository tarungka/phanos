import { useState, useEffect } from "react";
import { ThemeProvider } from "next-themes";
import { ChatView } from "@/components/chat/ChatView";
import { BrowserDebug } from "@/components/BrowserDebug";

function App() {
  const [route, setRoute] = useState(window.location.hash);

  useEffect(() => {
    const onHashChange = () => setRoute(window.location.hash);
    window.addEventListener("hashchange", onHashChange);
    return () => window.removeEventListener("hashchange", onHashChange);
  }, []);

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      {route === "#/browser-debug" ? <BrowserDebug /> : <ChatView />}
    </ThemeProvider>
  );
}

export default App;
