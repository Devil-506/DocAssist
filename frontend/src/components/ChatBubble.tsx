import { useState } from "react";
import type { Source } from "../lib/api";

export type MessageStatus = "pending" | "streaming" | "done" | "error";

export interface LiveResult {
  generated_sql: string | null;
  columns: string[];
  rows: Record<string, unknown>[];
}

export interface ChatBubbleProps {
  role: "user" | "assistant";
  text: string;
  status?: MessageStatus;
  sources?: Source[];
  liveResult?: LiveResult;
  feedback?: "up" | "down" | null;
  onFeedback?: (vote: "up" | "down") => void;
}

/**
 * A single chat message bubble. Presentational: given a message and a
 * feedback callback, it renders itself and reports interactions upward.
 * ChatWindow owns state (the message list, which query id maps to which
 * message); this component doesn't know how any of that is stored.
 */
export function ChatBubble({ role, text, status = "done", sources, liveResult, feedback, onFeedback }: ChatBubbleProps) {
  const [openSource, setOpenSource] = useState<number | null>(null);
  const [showSql, setShowSql] = useState(false);
  const isError = role === "assistant" && status === "error";
  const isPending = role === "assistant" && status === "pending";
  const isDone = role === "assistant" && status === "done";

  return (
    <div className={`bubble-row ${role}`}>
      <div className={`bubble ${role}${isError ? " error" : ""}`}>
        {isPending ? (
          <p className="text muted">
            Recherche en cours{" "}
            <span className="typing-dots">
              <span></span>
              <span></span>
              <span></span>
            </span>
          </p>
        ) : (
          <p className="text">
            {text}
            {status === "streaming" && <span className="stream-cursor" aria-hidden="true" />}
          </p>
        )}

        {!isPending && sources && sources.length > 0 && (
          <div className="sources">
            <span className="sources-label">Sources — cliquer pour voir l'extrait</span>
            {sources.map((s, i) => (
              <div key={`${s.source}-${i}`} style={{ width: openSource === i ? "100%" : "auto" }}>
                <button
                  type="button"
                  className="source-tag source-tag-btn"
                  onClick={() => setOpenSource(openSource === i ? null : i)}
                >
                  {s.source}
                  {s.page ? `, p.${s.page}` : ""}
                </button>
                {openSource === i && <div className="source-excerpt">{s.excerpt}…</div>}
              </div>
            ))}
          </div>
        )}

        {!isPending && liveResult && (
          <div className="sources">
            <span className="sources-label">Requête exécutée en direct — transparence totale</span>
            <button type="button" className="source-tag source-tag-btn" onClick={() => setShowSql((v) => !v)}>
              {liveResult.rows.length} ligne(s) — voir la requête
            </button>
            {showSql && (
              <div className="source-excerpt sql-block">
                <code>{liveResult.generated_sql ?? "(aucune requête générée)"}</code>
                {liveResult.rows.length > 0 && (
                  <table className="result-table">
                    <thead>
                      <tr>
                        {liveResult.columns.map((c) => (
                          <th key={c}>{c}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {liveResult.rows.map((r, i) => (
                        <tr key={i}>
                          {liveResult.columns.map((c) => (
                            <td key={c}>{String(r[c])}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            )}
          </div>
        )}

        {isDone && onFeedback && (
          <div className="feedback-row">
            <button
              type="button"
              className={`feedback-btn ${feedback === "up" ? "active" : ""}`}
              onClick={() => onFeedback("up")}
              aria-label="Réponse utile"
              title="Réponse utile"
            >
              ▲
            </button>
            <button
              type="button"
              className={`feedback-btn ${feedback === "down" ? "active down" : ""}`}
              onClick={() => onFeedback("down")}
              aria-label="Réponse pas utile"
              title="Réponse pas utile"
            >
              ▼
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
