import { useEffect, useState } from "react";
import { ChatWindow } from "./components/ChatWindow";
import { StatusBar } from "./components/StatusBar";
import { Library } from "./components/Library";
import { Dashboard } from "./components/Dashboard";
import { Login } from "./components/Login";
import { getToken, clearToken } from "./lib/api";

type Tab = "chat" | "library" | "dashboard";

export function App() {
  const [tab, setTab] = useState<Tab>("chat");
  const [authed, setAuthed] = useState(() => !!getToken());

  useEffect(() => {
    function onUnauthorized() {
      setAuthed(false);
    }
    window.addEventListener("docassist:unauthorized", onUnauthorized);
    return () => window.removeEventListener("docassist:unauthorized", onUnauthorized);
  }, []);

  if (!authed) {
    return <Login onSuccess={() => setAuthed(true)} />;
  }

  function handleLogout() {
    clearToken();
    setAuthed(false);
  }

  return (
    <div className="app-frame">
      <header className="app-header">
        <div className="mark">
          <span className="dot"></span>
          <h1>DocAssist</h1>
        </div>
        <p>Assistant documentaire interne — recherche dans la documentation technique à partir d'un modèle exécuté localement.</p>
        <StatusBar onLogout={handleLogout} />

        <nav className="tab-nav">
          <button className={tab === "chat" ? "active" : ""} onClick={() => setTab("chat")}>
            Chat
          </button>
          <button className={tab === "library" ? "active" : ""} onClick={() => setTab("library")}>
            Bibliothèque
          </button>
          <button className={tab === "dashboard" ? "active" : ""} onClick={() => setTab("dashboard")}>
            Tableau de bord
          </button>
        </nav>
      </header>
      <div className="scan-line"></div>

      {tab === "chat" && <ChatWindow />}
      {tab === "library" && <Library />}
      {tab === "dashboard" && <Dashboard />}
    </div>
  );
}
