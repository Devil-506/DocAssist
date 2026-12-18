import { useEffect, useRef, useState } from "react";
import { ChatBubble, type MessageStatus, type LiveResult } from "./ChatBubble";
import { askStream, askLive, sendFeedback, getCapabilities, type Source, type HistoryTurn } from "../lib/api";

interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: MessageStatus;
  sources?: Source[];
  liveResult?: LiveResult;
  queryId?: number;
  feedback?: "up" | "down" | null;
  // Which mode this exchange was asked in. A live-DB answer is a raw row
  // dump, not a grounded document answer — folding it into the RAG
  // prompt as "conversation so far" after switching back to documents
  // mode would feed the model unrelated, differently-shaped content.
  mode: "documents" | "live";
  // Greetings/thanks and their replies: shown, but never sent back as
  // conversation context (they'd only add noise to the document search).
  smalltalk?: boolean;
}

const EXAMPLE_QUESTIONS = [
  "Combien de jours de télétravail sont autorisés par semaine ?",
  "Quelles dépenses ne sont pas remboursables ?",
];

let nextId = 0;
function makeId() {
  nextId += 1;
  return `m${nextId}`;
}

export function ChatWindow() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [category, setCategory] = useState("");
  const [liveDbAvailable, setLiveDbAvailable] = useState(false);
  const [mode, setMode] = useState<"documents" | "live">("documents");
  const listEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    getCapabilities().then((c) => setLiveDbAvailable(c.live_db_enabled));
  }, []);

  function scrollToEnd() {
    requestAnimationFrame(() => {
      listEndRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    });
  }

  // What gets sent as conversation context for follow-up questions
  // ("et pour les stagiaires ?"). Only completed exchanges from the
  // *current* mode count — a still-pending or failed message has no real
  // content to fold in, and a live-DB exchange isn't a document answer.
  function buildHistory(): HistoryTurn[] {
    return messages
      .filter((m) => m.status === "done" && m.text.trim() && m.mode === mode && !m.smalltalk)
      .map((m) => ({ role: m.role, content: m.text }));
  }

  async function sendQuestion(question: string) {
    const trimmed = question.trim();
    if (!trimmed || busy) return;

    const history = buildHistory();
    const userMsg: Message = { id: makeId(), role: "user", text: trimmed, status: "done", mode };
    const pendingId = makeId();
    const pendingMsg: Message = { id: pendingId, role: "assistant", text: "", status: "pending", mode };

    setMessages((prev) => [...prev, userMsg, pendingMsg]);
    setInput("");
    setBusy(true);
    scrollToEnd();

    try {
      if (mode === "live") {
        const result = await askLive(trimmed);
        setMessages((prev) =>
          prev.map((m) =>
            m.id === pendingId
              ? {
                  ...m,
                  text: result.answer,
                  liveResult: { generated_sql: result.generated_sql, columns: result.columns, rows: result.rows },
                  status: "done",
                }
              : m,
          ),
        );
      } else {
        // The answer is shown as it is written. The first token flips the
        // bubble from "Recherche en cours…" to a live, growing text.
        const result = await askStream(trimmed, category || null, history, {
          onSources: (sources) =>
            setMessages((prev) => prev.map((m) => (m.id === pendingId ? { ...m, sources } : m))),
          onToken: (piece) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === pendingId ? { ...m, text: m.text + piece, status: "streaming" } : m)),
            );
            scrollToEnd();
          },
        });
        // Final state comes from the complete answer, not from the pieces,
        // so what is displayed always matches what the server logged.
        setMessages((prev) =>
          prev.map((m) => {
            if (m.id === pendingId) {
              return {
                ...m,
                text: result.answer,
                sources: result.sources,
                status: "done",
                // No id (small talk) => no feedback buttons: nothing was logged to rate.
                queryId: result.id ?? undefined,
                feedback: null,
                smalltalk: result.smalltalk,
              };
            }
            // the user's own greeting/thanks is small talk too
            if (m.id === userMsg.id && result.smalltalk) return { ...m, smalltalk: true };
            return m;
          }),
        );
      }
    } catch (err) {
      const message = err instanceof Error ? err.message : "Erreur inconnue";
      setMessages((prev) =>
        prev.map((m) => (m.id === pendingId ? { ...m, text: `Échec de la requête : ${message}`, status: "error" } : m)),
      );
    } finally {
      setBusy(false);
      scrollToEnd();
    }
  }

  async function handleFeedback(messageId: string, queryId: number, vote: "up" | "down") {
    setMessages((prev) => prev.map((m) => (m.id === messageId ? { ...m, feedback: vote } : m)));
    try {
      await sendFeedback(queryId, vote);
    } catch {
      setMessages((prev) => prev.map((m) => (m.id === messageId ? { ...m, feedback: null } : m)));
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    sendQuestion(input);
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendQuestion(input);
    }
  }

  function autoResize() {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 140) + "px";
  }

  return (
    <>
      <div className="scope-bar">
        {liveDbAvailable && (
          <>
            <label htmlFor="modeSelect">Mode</label>
            <select id="modeSelect" value={mode} onChange={(e) => setMode(e.target.value as "documents" | "live")}>
              <option value="documents">Documents indexés</option>
              <option value="live">Base de données en direct</option>
            </select>
          </>
        )}
        {mode === "documents" && (
          <>
            <label htmlFor="scopeCategory">Portée</label>
            <select id="scopeCategory" value={category} onChange={(e) => setCategory(e.target.value)}>
              <option value="">Tous les documents</option>
              <option value="Sécurité">Sécurité</option>
              <option value="Maintenance">Maintenance</option>
              <option value="RH">RH</option>
              <option value="Finance">Finance</option>
              <option value="Base de données">Base de données</option>
            </select>
          </>
        )}
        {mode === "live" && (
          <span className="live-badge">⚠ requêtes SQL générées et exécutées en lecture seule</span>
        )}
      </div>

      <div className="message-list">
        {messages.length === 0 && (
          <div className="empty-state">
            <div>
              Pose une question sur la documentation indexée. Les réponses sont construites uniquement à partir des
              documents fournis, avec leurs sources.
            </div>
            <div className="examples">
              {EXAMPLE_QUESTIONS.map((q) => (
                <button key={q} type="button" className="example-btn" onClick={() => sendQuestion(q)}>
                  « {q} »
                </button>
              ))}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <ChatBubble
            key={m.id}
            role={m.role}
            text={m.text}
            status={m.status}
            sources={m.sources}
            liveResult={m.liveResult}
            feedback={m.feedback}
            onFeedback={
              m.queryId !== undefined ? (vote) => handleFeedback(m.id, m.queryId!, vote) : undefined
            }
          />
        ))}
        <div ref={listEndRef} />
      </div>

      <div className="composer">
        <form onSubmit={handleSubmit}>
          <textarea
            ref={textareaRef}
            placeholder="Écrire une question… (Entrée pour envoyer, Maj+Entrée pour une nouvelle ligne)"
            rows={1}
            value={input}
            onChange={(e) => {
              setInput(e.target.value);
              autoResize();
            }}
            onKeyDown={handleKeyDown}
          />
          <button type="submit" disabled={busy || !input.trim()}>
            Envoyer
          </button>
        </form>
      </div>
    </>
  );
}
