import { useEffect, useState } from "react";
import { getGaps, getStats, getHistory, exportGapsCsv, type GapItem, type Stats, type HistoryItem } from "../lib/api";

function timeAgo(ts: number): string {
  const diff = Date.now() / 1000 - ts;
  if (diff < 60) return "à l'instant";
  if (diff < 3600) return `il y a ${Math.floor(diff / 60)} min`;
  if (diff < 86400) return `il y a ${Math.floor(diff / 3600)} h`;
  return `il y a ${Math.floor(diff / 86400)} j`;
}

export function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null);
  const [gaps, setGaps] = useState<GapItem[] | null>(null);
  const [history, setHistory] = useState<HistoryItem[] | null>(null);

  useEffect(() => {
    getStats().then(setStats).catch(() => setStats(null));
    getGaps(10).then(setGaps).catch(() => setGaps([]));
    getHistory(10).then(setHistory).catch(() => setHistory([]));
  }, []);

  async function handleExport() {
    const blob = await exportGapsCsv();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "lacunes-documentaires.csv";
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="panel-view">
      <div className="stat-grid">
        <div className="stat-card">
          <span className="stat-value">{stats?.total_queries ?? "—"}</span>
          <span className="stat-label">questions posées</span>
        </div>
        <div className="stat-card warn">
          <span className="stat-value">{stats?.unanswered ?? "—"}</span>
          <span className="stat-label">sans réponse trouvée</span>
        </div>
        <div className="stat-card">
          <span className="stat-value">{stats?.feedback_up ?? "—"}</span>
          <span className="stat-label">réponses jugées utiles</span>
        </div>
        <div className="stat-card">
          <span className="stat-value">{stats?.feedback_down ?? "—"}</span>
          <span className="stat-label">réponses jugées inutiles</span>
        </div>
      </div>

      <div className="panel-section">
        <div className="panel-section-header">
          <h2>Lacunes documentaires</h2>
          <button type="button" className="ghost-btn" onClick={handleExport}>
            Exporter CSV
          </button>
        </div>
        <p className="hint">
          Questions auxquelles le système n'a pas trouvé de réponse dans les documents indexés — un signal direct
          de ce qui manque à la documentation, pas juste un défaut du modèle.
        </p>
        {gaps === null && <p className="hint">Chargement…</p>}
        {gaps && gaps.length === 0 && <p className="hint">Aucune lacune détectée pour l'instant.</p>}
        <div className="gap-list">
          {gaps?.map((g, i) => (
            <div className="gap-row" key={i}>
              <span className="gap-question">{g.question}</span>
              <span className="gap-count">{g.times_asked}×</span>
            </div>
          ))}
        </div>
      </div>

      <div className="panel-section">
        <h2>Historique récent</h2>
        <div className="history-list">
          {history?.map((h) => (
            <div className="history-row" key={h.id}>
              <div className="history-question">
                {h.question}
                {!h.found_answer && <span className="gap-badge">sans réponse</span>}
                {h.feedback === "up" && <span className="fb-badge up">▲</span>}
                {h.feedback === "down" && <span className="fb-badge down">▼</span>}
              </div>
              <span className="history-time">{timeAgo(h.asked_at)}</span>
            </div>
          ))}
          {history && history.length === 0 && <p className="hint">Aucune question posée pour l'instant.</p>}
        </div>
      </div>
    </div>
  );
}
