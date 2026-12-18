const DEFAULT_API_URL = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";
const STORAGE_KEY = "docassist_api_url";
const TOKEN_KEY = "docassist_token";

export function getApiUrl(): string {
  return (localStorage.getItem(STORAGE_KEY) ?? DEFAULT_API_URL).replace(/\/$/, "");
}

export function setApiUrl(url: string): void {
  localStorage.setItem(STORAGE_KEY, url.trim());
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

async function authedFetch(path: string, init?: RequestInit): Promise<Response> {
  const token = getToken();
  const res = await fetch(`${getApiUrl()}${path}`, {
    ...init,
    headers: {
      ...(init?.headers ?? {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  });
  if (res.status === 401) {
    clearToken();
    // Force the app back to the login screen — a stale/expired token
    // should never leave someone silently stuck on a broken app.
    window.dispatchEvent(new Event("docassist:unauthorized"));
  }
  return res;
}

export async function login(password: string): Promise<void> {
  const res = await fetch(`${getApiUrl()}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? "Échec de connexion");
  setToken(body.token);
}

export interface Source {
  source: string;
  page: number | null;
  excerpt: string;
}

export interface AskResponse {
  /** null for small talk ("bonjour", "merci"): nothing is logged, so there is nothing to rate. */
  id: number | null;
  answer: string;
  sources: Source[];
  found_answer: boolean;
  /** true when the reply was a natural small-talk answer, not a document answer. */
  smalltalk?: boolean;
}

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${getApiUrl()}/health`, { signal: AbortSignal.timeout(5000), cache: "no-store" });
    return res.ok;
  } catch {
    return false;
  }
}

export interface HistoryTurn {
  role: "user" | "assistant";
  content: string;
}

export async function ask(
  question: string,
  category?: string | null,
  history?: HistoryTurn[],
): Promise<AskResponse> {
  const res = await authedFetch(`/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, category: category || null, history: history?.length ? history : null }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(body.detail ?? `Erreur ${res.status}`);
  }
  return body as AskResponse;
}

export interface StreamHandlers {
  /** Called once, first: the excerpts the answer is grounded on. */
  onSources?: (sources: Source[]) => void;
  /** Called for every piece of the answer as the model writes it. */
  onToken?: (text: string) => void;
}

/**
 * Same as ask(), but the answer arrives piece by piece (newline-delimited
 * JSON from /ask/stream), so the interface can show words as they are
 * written instead of a blank wait. Resolves with the complete answer, like
 * ask() does. Against an older backend without /ask/stream it falls back
 * to ask(), so the interface keeps working either way.
 */
export async function askStream(
  question: string,
  category?: string | null,
  history?: HistoryTurn[],
  handlers: StreamHandlers = {},
): Promise<AskResponse> {
  const res = await authedFetch(`/ask/stream`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question, category: category || null, history: history?.length ? history : null }),
  });

  if (res.status === 404 || !res.body) {
    const full = await ask(question, category, history);
    handlers.onSources?.(full.sources);
    handlers.onToken?.(full.answer);
    return full;
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail ?? `Erreur ${res.status}`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let sources: Source[] = [];
  let final: AskResponse | null = null;

  function handleLine(line: string) {
    if (!line.trim()) return;
    const event = JSON.parse(line);
    if (event.type === "sources") {
      sources = event.sources;
      handlers.onSources?.(sources);
    } else if (event.type === "token") {
      handlers.onToken?.(event.text);
    } else if (event.type === "done") {
      final = {
        id: event.id ?? null,
        answer: event.answer,
        sources,
        found_answer: event.found_answer,
        smalltalk: Boolean(event.smalltalk),
      };
    } else if (event.type === "error") {
      throw new Error(event.detail ?? "Erreur pendant la génération");
    }
  }

  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    // A network chunk can end in the middle of a line: only complete
    // lines are parsed, the remainder waits for the next chunk.
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    lines.forEach(handleLine);
  }
  buffer += decoder.decode();
  handleLine(buffer);

  if (!final) throw new Error("Réponse interrompue avant la fin");
  return final;
}

export async function sendFeedback(queryId: number, vote: "up" | "down"): Promise<void> {
  const res = await authedFetch(`/queries/${queryId}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ vote }),
  });
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
}

// ---- documents ----------------------------------------------------------

export interface DocumentInfo {
  id: number;
  filename: string;
  category: string;
  chunk_count: number;
  uploaded_at: number;
}

export async function listDocuments(): Promise<DocumentInfo[]> {
  const res = await authedFetch(`/documents`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.json();
}

export async function uploadDocument(file: File, category: string): Promise<{ filename: string; chunks_indexed: number }> {
  const form = new FormData();
  form.append("file", file);
  form.append("category", category);
  const res = await authedFetch(`/documents/upload`, { method: "POST", body: form });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Erreur ${res.status}`);
  return body;
}

export async function deleteDocument(filename: string): Promise<void> {
  const res = await authedFetch(`/documents/${encodeURIComponent(filename)}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
}

export async function reindexAll(): Promise<{ files_indexed: number; chunks_indexed: number }> {
  const res = await authedFetch(`/documents/reindex`, { method: "POST" });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Erreur ${res.status}`);
  return body;
}

// ---- analytics ----------------------------------------------------------

export interface HistoryItem {
  id: number;
  question: string;
  answer: string;
  found_answer: number;
  feedback: string | null;
  asked_at: number;
}

export interface GapItem {
  question: string;
  times_asked: number;
  last_asked: number;
}

export interface Stats {
  total_queries: number;
  unanswered: number;
  feedback_up: number;
  feedback_down: number;
}

export async function getHistory(limit = 50): Promise<HistoryItem[]> {
  const res = await authedFetch(`/history?limit=${limit}`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.json();
}

export async function getGaps(limit = 50): Promise<GapItem[]> {
  const res = await authedFetch(`/analytics/gaps?limit=${limit}`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.json();
}

export async function exportGapsCsv(): Promise<Blob> {
  const res = await authedFetch(`/analytics/gaps/export`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.blob();
}

export async function getStats(): Promise<Stats> {
  const res = await authedFetch(`/analytics/stats`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.json();
}

// ---- capabilities ---------------------------------------------------------

export async function getCapabilities(): Promise<{ live_db_enabled: boolean }> {
  const res = await authedFetch(`/capabilities`);
  if (!res.ok) return { live_db_enabled: false };
  return res.json();
}

// ---- Mode A: database snapshot ingestion ----------------------------------

export interface DbSourceInfo {
  id: number;
  name: string;
  sql_query: string;
  category: string;
  row_count: number;
  last_synced_at: number | null;
}

export async function listDbSources(): Promise<DbSourceInfo[]> {
  const res = await authedFetch(`/db-sources`);
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
  return res.json();
}

export async function previewDbSource(sql_query: string): Promise<{ columns: string[]; rows: Record<string, unknown>[] }> {
  const res = await authedFetch(`/db-sources/preview`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: "_preview", sql_query }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Erreur ${res.status}`);
  return body;
}

export async function createDbSource(name: string, sql_query: string, category: string): Promise<void> {
  const res = await authedFetch(`/db-sources`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, sql_query, category }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Erreur ${res.status}`);
}

export async function syncDbSource(id: number): Promise<void> {
  const res = await authedFetch(`/db-sources/${id}/sync`, { method: "POST" });
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
}

export async function deleteDbSource(id: number): Promise<void> {
  const res = await authedFetch(`/db-sources/${id}`, { method: "DELETE" });
  if (!res.ok) throw new Error(`Erreur ${res.status}`);
}

// ---- Mode B: live guarded query --------------------------------------------

export interface LiveAskResponse {
  answer: string;
  generated_sql: string | null;
  columns: string[];
  rows: Record<string, unknown>[];
  row_count: number;
}

export async function askLive(question: string): Promise<LiveAskResponse> {
  const res = await authedFetch(`/ask/live`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail ?? `Erreur ${res.status}`);
  return body;
}
