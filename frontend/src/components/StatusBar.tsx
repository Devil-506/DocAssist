import { useEffect, useState } from "react";
import { checkHealth, getApiUrl, setApiUrl } from "../lib/api";

export function StatusBar({ onLogout }: { onLogout: () => void }) {
  const [url, setUrl] = useState(getApiUrl());
  const [connected, setConnected] = useState<boolean | null>(null);
  const [configOpen, setConfigOpen] = useState(false);

  async function refresh() {
    const ok = await checkHealth();
    setConnected(ok);
  }

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, 8000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);

  const ledClass = connected === null ? "led" : connected ? "led ok" : "led err";
  const label = connected === null ? "vérification" : connected ? "connecté" : "inaccessible";

  return (
    <>
      <div className="status-readout">
        <span className="status-badge">
          <span className={ledClass}></span>
          {label}
        </span>
        <button type="button" className="config-toggle" onClick={() => setConfigOpen((v) => !v)}>
          {configOpen ? "fermer" : "configurer"}
        </button>
        <button type="button" className="config-toggle" onClick={onLogout}>
          déconnexion
        </button>
      </div>

      {configOpen && (
        <div className="config-panel">
          <label htmlFor="apiUrl">Adresse API</label>
          <input
            id="apiUrl"
            type="text"
            value={url}
            spellCheck={false}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={() => {
              setApiUrl(url);
              refresh();
            }}
          />
        </div>
      )}
    </>
  );
}
