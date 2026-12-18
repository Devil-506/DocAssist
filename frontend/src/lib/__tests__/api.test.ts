import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  login,
  getToken,
  setToken,
  clearToken,
  getApiUrl,
  setApiUrl,
  ask,
  askStream,
  checkHealth,
} from "../api";

function mockFetchOnce(status: number, body: unknown, headers?: Record<string, string>) {
  return vi.fn().mockResolvedValueOnce({
    ok: status >= 200 && status < 300,
    status,
    headers: new Headers(headers ?? {}),
    json: async () => body,
  } as Response);
}

describe("token storage", () => {
  it("returns null when no token is stored", () => {
    expect(getToken()).toBeNull();
  });

  it("stores and retrieves a token", () => {
    setToken("abc123");
    expect(getToken()).toBe("abc123");
  });

  it("clears a stored token", () => {
    setToken("abc123");
    clearToken();
    expect(getToken()).toBeNull();
  });
});

describe("API URL", () => {
  it("falls back to the default when nothing is configured", () => {
    expect(getApiUrl()).toBe("http://localhost:8000");
  });

  it("strips a trailing slash from a configured URL", () => {
    setApiUrl("http://example.com:9000/");
    expect(getApiUrl()).toBe("http://example.com:9000");
  });
});

describe("login", () => {
  afterEach(() => vi.restoreAllMocks());

  it("stores the token on success", async () => {
    globalThis.fetch = mockFetchOnce(200, { token: "real-token-value" });
    await login("correct-password");
    expect(getToken()).toBe("real-token-value");
  });

  it("throws with the server's message and does not store a token on failure", async () => {
    globalThis.fetch = mockFetchOnce(401, { detail: "Mot de passe incorrect" });
    await expect(login("wrong")).rejects.toThrow("Mot de passe incorrect");
    expect(getToken()).toBeNull();
  });
});

describe("authedFetch behavior (via ask())", () => {
  afterEach(() => vi.restoreAllMocks());

  it("attaches the stored token as a Bearer header", async () => {
    setToken("my-session-token");
    const fetchMock = mockFetchOnce(200, { id: 1, answer: "hi", sources: [], found_answer: true });
    globalThis.fetch = fetchMock;

    await ask("a question");

    const [, init] = fetchMock.mock.calls[0];
    const headers = init.headers as Record<string, string>;
    expect(headers["Authorization"]).toBe("Bearer my-session-token");
  });

  it("sends no Authorization header when logged out", async () => {
    const fetchMock = mockFetchOnce(200, { id: 1, answer: "hi", sources: [], found_answer: true });
    globalThis.fetch = fetchMock;

    await ask("a question");

    const [, init] = fetchMock.mock.calls[0];
    const headers = init.headers as Record<string, string>;
    expect(headers["Authorization"]).toBeUndefined();
  });

  it("clears the token and dispatches docassist:unauthorized on a 401", async () => {
    setToken("stale-token");
    globalThis.fetch = mockFetchOnce(401, { detail: "Session invalide ou expirée" });

    const handler = vi.fn();
    window.addEventListener("docassist:unauthorized", handler);

    await expect(ask("a question")).rejects.toThrow();

    expect(getToken()).toBeNull();
    expect(handler).toHaveBeenCalledOnce();

    window.removeEventListener("docassist:unauthorized", handler);
  });

  it("sends the category filter only when provided", async () => {
    const fetchMock = mockFetchOnce(200, { id: 1, answer: "hi", sources: [], found_answer: true });
    globalThis.fetch = fetchMock;

    await ask("a question", "RH");

    const [, init] = fetchMock.mock.calls[0];
    const body = JSON.parse(init.body as string);
    expect(body).toEqual({ question: "a question", category: "RH", history: null });
  });

  it("omits history when none is given, or an empty list is given", async () => {
    const fetchMock = mockFetchOnce(200, { id: 1, answer: "hi", sources: [], found_answer: true });
    globalThis.fetch = fetchMock;

    await ask("a question", null, []);

    const [, init] = fetchMock.mock.calls[0];
    const body = JSON.parse(init.body as string);
    expect(body.history).toBeNull();
  });

  it("sends prior turns as history when provided", async () => {
    const fetchMock = mockFetchOnce(200, { id: 1, answer: "hi", sources: [], found_answer: true });
    globalThis.fetch = fetchMock;

    const history = [
      { role: "user" as const, content: "Combien de jours de télétravail ?" },
      { role: "assistant" as const, content: "3 jours par semaine." },
    ];
    await ask("et pour les stagiaires ?", null, history);

    const [, init] = fetchMock.mock.calls[0];
    const body = JSON.parse(init.body as string);
    expect(body.history).toEqual(history);
  });
});

describe("checkHealth", () => {
  afterEach(() => vi.restoreAllMocks());

  it("returns true when the backend responds ok", async () => {
    globalThis.fetch = mockFetchOnce(200, { ok: true });
    expect(await checkHealth()).toBe(true);
  });

  it("returns false on a network error rather than throwing", async () => {
    globalThis.fetch = vi.fn().mockRejectedValueOnce(new Error("network down"));
    expect(await checkHealth()).toBe(false);
  });
});


// ---- streaming ------------------------------------------------------------

function streamResponse(chunks: string[], status = 200): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream({
    start(controller) {
      for (const c of chunks) controller.enqueue(encoder.encode(c));
      controller.close();
    },
  });
  return { ok: status < 300, status, body, headers: new Headers(), json: async () => ({}) } as unknown as Response;
}

const ev = (o: object) => JSON.stringify(o) + "\n";

describe("askStream", () => {
  afterEach(() => vi.restoreAllMocks());

  it("delivers sources first, then tokens, and resolves with the full answer", async () => {
    const sources = [{ source: "a.md", page: null, excerpt: "x" }];
    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      streamResponse([
        ev({ type: "sources", sources }),
        ev({ type: "token", text: "Trois " }),
        ev({ type: "token", text: "jours." }),
        ev({ type: "done", id: 7, answer: "Trois jours.", found_answer: true }),
      ]),
    );
    const order: string[] = [];
    const result = await askStream("q", null, [], {
      onSources: () => order.push("sources"),
      onToken: (t) => order.push(t),
    });
    expect(order).toEqual(["sources", "Trois ", "jours."]);
    expect(result).toEqual({ id: 7, answer: "Trois jours.", sources, found_answer: true, smalltalk: false });
  });

  it("reassembles events split across network chunks (even mid-line, mid-character)", async () => {
    const whole =
      ev({ type: "sources", sources: [] }) +
      ev({ type: "token", text: "télétravail" }) +
      ev({ type: "done", id: 1, answer: "télétravail", found_answer: true });
    // cut at awkward places, including inside the multi-byte "é"
    const bytes = new TextEncoder().encode(whole);
    const cut1 = 20;
    const cut2 = whole.indexOf("é") + 1; // splits the 2-byte character
    const parts = [bytes.slice(0, cut1), bytes.slice(cut1, cut2), bytes.slice(cut2)];
    const body = new ReadableStream({
      start(controller) {
        parts.forEach((p) => controller.enqueue(p));
        controller.close();
      },
    });
    globalThis.fetch = vi.fn().mockResolvedValueOnce({ ok: true, status: 200, body, headers: new Headers() } as unknown as Response);
    const tokens: string[] = [];
    const result = await askStream("q", null, [], { onToken: (t) => tokens.push(t) });
    expect(tokens.join("")).toBe("télétravail");
    expect(result.answer).toBe("télétravail");
  });

  it("passes small-talk replies through with a null id and the smalltalk flag", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      streamResponse([
        ev({ type: "sources", sources: [] }),
        ev({ type: "token", text: "Bonjour !" }),
        ev({ type: "done", id: null, answer: "Bonjour !", found_answer: true, smalltalk: true }),
      ]),
    );
    const result = await askStream("bonjour");
    expect(result.id).toBeNull();
    expect(result.smalltalk).toBe(true);
  });

  it("sends the question, category and history, with the auth token", async () => {
    setToken("tok");
    const fetchMock = vi.fn().mockResolvedValueOnce(streamResponse([ev({ type: "done", id: 1, answer: "a", found_answer: true })]));
    globalThis.fetch = fetchMock;
    await askStream("q?", "RH", [{ role: "user", content: "avant" }]);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toContain("/ask/stream");
    expect(JSON.parse(init.body)).toEqual({ question: "q?", category: "RH", history: [{ role: "user", content: "avant" }] });
    expect(init.headers.Authorization).toBe("Bearer tok");
  });

  it("throws the server's message when the request is rejected before streaming", async () => {
    globalThis.fetch = mockFetchOnce(503, { detail: "Index vide" }) as unknown as typeof fetch;
    // mockFetchOnce responses have no body stream: make one that is a real error response
    globalThis.fetch = vi.fn().mockResolvedValueOnce({
      ok: false,
      status: 503,
      body: new ReadableStream(),
      headers: new Headers(),
      json: async () => ({ detail: "Index vide" }),
    } as unknown as Response);
    await expect(askStream("q")).rejects.toThrow("Index vide");
  });

  it("throws when the server reports an error event mid-stream", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce(
      streamResponse([ev({ type: "token", text: "par" }), ev({ type: "error", detail: "Ollama s'est arrêté" })]),
    );
    await expect(askStream("q")).rejects.toThrow("Ollama s'est arrêté");
  });

  it("throws when the stream ends without a done event (connection cut)", async () => {
    globalThis.fetch = vi.fn().mockResolvedValueOnce(streamResponse([ev({ type: "token", text: "par" })]));
    await expect(askStream("q")).rejects.toThrow(/interrompue/);
  });

  it("falls back to the non-streaming /ask against an older backend (404)", async () => {
    const full = { id: 3, answer: "Réponse complète", sources: [], found_answer: true };
    globalThis.fetch = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 404, body: null, headers: new Headers(), json: async () => ({}) } as unknown as Response)
      .mockResolvedValueOnce({ ok: true, status: 200, headers: new Headers(), json: async () => full } as unknown as Response);
    const tokens: string[] = [];
    const result = await askStream("q", null, [], { onToken: (t) => tokens.push(t) });
    expect(result).toEqual(full);
    expect(tokens).toEqual(["Réponse complète"]);
  });
});
