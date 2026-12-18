import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ChatWindow } from "../ChatWindow";
import * as api from "../../lib/api";

vi.mock("../../lib/api", () => ({
  askStream: vi.fn(),
  askLive: vi.fn(),
  sendFeedback: vi.fn(),
  getCapabilities: vi.fn(),
}));

const answerFixture = {
  id: 42,
  answer: "Vous pouvez télétravailler jusqu'à 3 jours par semaine.",
  sources: [{ source: "policy.md", page: null, excerpt: "3 days per week" }],
  found_answer: true,
};

describe("ChatWindow - documents mode", () => {
  beforeEach(() => {
    vi.mocked(api.getCapabilities).mockResolvedValue({ live_db_enabled: false });
    vi.mocked(api.askStream).mockReset();
    vi.mocked(api.sendFeedback).mockReset();
  });

  it("shows example questions when there are no messages yet", () => {
    render(<ChatWindow />);
    expect(screen.getByText(/Combien de jours de télétravail/)).toBeInTheDocument();
  });

  it("clicking an example question sends it and renders the answer", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce(answerFixture);
    const user = userEvent.setup();
    render(<ChatWindow />);

    await user.click(screen.getByText(/« Combien de jours de télétravail/));

    expect(await screen.findByText(answerFixture.answer)).toBeInTheDocument();
    expect(screen.getByText("policy.md")).toBeInTheDocument();
    expect(api.askStream).toHaveBeenCalledWith("Combien de jours de télétravail sont autorisés par semaine ?", null, [], expect.anything());
  });

  it("typing and pressing Enter sends the question", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce(answerFixture);
    const user = userEvent.setup();
    render(<ChatWindow />);

    const textarea = screen.getByPlaceholderText(/Écrire une question/);
    await user.type(textarea, "Ma question personnalisée{Enter}");

    expect(await screen.findByText("Ma question personnalisée")).toBeInTheDocument();
    expect(api.askStream).toHaveBeenCalledWith("Ma question personnalisée", null, [], expect.anything());
  });

  it("Shift+Enter adds a newline instead of sending", async () => {
    const user = userEvent.setup();
    render(<ChatWindow />);

    const textarea = screen.getByPlaceholderText(/Écrire une question/) as HTMLTextAreaElement;
    await user.type(textarea, "line one{Shift>}{Enter}{/Shift}line two");

    expect(api.askStream).not.toHaveBeenCalled();
    expect(textarea.value).toContain("\n");
  });

  it("shows an error bubble when ask() rejects, without crashing", async () => {
    vi.mocked(api.askStream).mockRejectedValueOnce(new Error("Erreur 503"));
    const user = userEvent.setup();
    render(<ChatWindow />);

    await user.type(screen.getByPlaceholderText(/Écrire une question/), "test{Enter}");

    expect(await screen.findByText(/Échec de la requête : Erreur 503/)).toBeInTheDocument();
  });

  it("sends the selected category as a scope filter", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce(answerFixture);
    const user = userEvent.setup();
    render(<ChatWindow />);

    await user.selectOptions(screen.getByLabelText("Portée"), "RH");
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "test{Enter}");

    expect(api.askStream).toHaveBeenCalledWith("test", "RH", [], expect.anything());
  });

  it("sends prior exchanges as history on a follow-up question", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce(answerFixture);
    const user = userEvent.setup();
    render(<ChatWindow />);

    // First exchange.
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "Combien de jours ?{Enter}");
    await screen.findByText(answerFixture.answer);

    // Follow-up: the first question and its answer should now be sent as history.
    vi.mocked(api.askStream).mockResolvedValueOnce({ ...answerFixture, id: 43, answer: "Pareil pour eux." });
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "et pour les stagiaires ?{Enter}");
    await screen.findByText("Pareil pour eux.");

    expect(api.askStream).toHaveBeenLastCalledWith("et pour les stagiaires ?", null, [
      { role: "user", content: "Combien de jours ?" },
      { role: "assistant", content: answerFixture.answer },
    ], expect.anything());
  });

  it("shows the answer growing token by token, then the final answer with feedback buttons", async () => {
    let release: (v: typeof answerFixture) => void = () => {};
    vi.mocked(api.askStream).mockImplementationOnce((_q, _c, _h, handlers) => {
      handlers?.onSources?.(answerFixture.sources);
      handlers?.onToken?.("Vous pouvez ");
      return new Promise((resolve) => {
        release = resolve;
      });
    });
    const user = userEvent.setup();
    render(<ChatWindow />);
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "télétravail ?{Enter}");

    // Mid-stream: partial text visible, sources already shown, no feedback buttons yet.
    expect(await screen.findByText(/Vous pouvez/)).toBeInTheDocument();
    expect(screen.getByText("policy.md")).toBeInTheDocument();
    expect(screen.queryByLabelText("Réponse utile")).not.toBeInTheDocument();
    expect(screen.queryByText(/Recherche en cours/)).not.toBeInTheDocument();

    release(answerFixture);
    expect(await screen.findByText(answerFixture.answer)).toBeInTheDocument();
    expect(await screen.findByLabelText("Réponse utile")).toBeInTheDocument();
  });

  it("small talk gets a reply with no feedback buttons and no sources", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce({
      id: null,
      answer: "Bonjour ! Je suis DocAssist.",
      sources: [],
      found_answer: true,
      smalltalk: true,
    });
    const user = userEvent.setup();
    render(<ChatWindow />);
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "salut{Enter}");
    expect(await screen.findByText("Bonjour ! Je suis DocAssist.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Réponse utile")).not.toBeInTheDocument();
  });

  it("small talk is not sent back as conversation history, but real exchanges still are", async () => {
    vi.mocked(api.askStream)
      .mockResolvedValueOnce({ id: null, answer: "Bonjour !", sources: [], found_answer: true, smalltalk: true })
      .mockResolvedValueOnce(answerFixture)
      .mockResolvedValueOnce({ ...answerFixture, id: 43, answer: "Pareil." });
    const user = userEvent.setup();
    render(<ChatWindow />);
    const box = () => screen.getByPlaceholderText(/Écrire une question/);

    await user.type(box(), "bonjour{Enter}");
    await screen.findByText("Bonjour !");
    await user.type(box(), "Combien de jours ?{Enter}");
    await screen.findByText(answerFixture.answer);
    // the question after a greeting must NOT carry the greeting as context
    expect(vi.mocked(api.askStream).mock.calls[1][2]).toEqual([]);

    await user.type(box(), "et les stagiaires ?{Enter}");
    await screen.findByText("Pareil.");
    // ...but it does carry the real exchange
    expect(vi.mocked(api.askStream).mock.calls[2][2]).toEqual([
      { role: "user", content: "Combien de jours ?" },
      { role: "assistant", content: answerFixture.answer },
    ]);
  });

  it("a still-streaming answer is not sent as history for the next question", async () => {
    vi.mocked(api.askStream).mockImplementationOnce((_q, _c, _h, handlers) => {
      handlers?.onToken?.("réponse partielle");
      return new Promise(() => {}); // never finishes
    });
    const user = userEvent.setup();
    render(<ChatWindow />);
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "première{Enter}");
    await screen.findByText(/réponse partielle/);
    // busy: a second question is refused while the first is still streaming
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "seconde{Enter}");
    expect(api.askStream).toHaveBeenCalledTimes(1);
  });

  it("a failure in the middle of the stream replaces the partial text with an error", async () => {
    vi.mocked(api.askStream).mockImplementationOnce(async (_q, _c, _h, handlers) => {
      handlers?.onToken?.("début de répon");
      throw new Error("Ollama s'est arrêté");
    });
    const user = userEvent.setup();
    render(<ChatWindow />);
    await user.type(screen.getByPlaceholderText(/Écrire une question/), "question{Enter}");
    expect(await screen.findByText(/Échec de la requête : Ollama s'est arrêté/)).toBeInTheDocument();
    expect(screen.queryByText(/début de répon/)).not.toBeInTheDocument();
  });

  it("clicking feedback calls sendFeedback with the answer's query id", async () => {
    vi.mocked(api.askStream).mockResolvedValueOnce(answerFixture);
    vi.mocked(api.sendFeedback).mockResolvedValueOnce(undefined);
    const user = userEvent.setup();
    render(<ChatWindow />);

    await user.click(screen.getByText(/« Combien de jours de télétravail/));
    await screen.findByText(answerFixture.answer);

    await user.click(screen.getByLabelText("Réponse utile"));
    await waitFor(() => expect(api.sendFeedback).toHaveBeenCalledWith(42, "up"));
  });

  it("does not show the mode selector when live DB is unavailable", async () => {
    render(<ChatWindow />);
    await waitFor(() => expect(api.getCapabilities).toHaveBeenCalled());
    expect(screen.queryByLabelText("Mode")).not.toBeInTheDocument();
  });
});

describe("ChatWindow - live query mode", () => {
  beforeEach(() => {
    vi.mocked(api.getCapabilities).mockResolvedValue({ live_db_enabled: true });
    vi.mocked(api.askLive).mockReset();
  });

  it("shows the mode selector when live DB is available", async () => {
    render(<ChatWindow />);
    expect(await screen.findByLabelText("Mode")).toBeInTheDocument();
  });

  it("switching to live mode calls askLive instead of ask, and hides the category filter", async () => {
    vi.mocked(api.askLive).mockResolvedValueOnce({
      answer: "Le Scanner IRM nécessite une maintenance.",
      generated_sql: "SELECT name FROM equipment WHERE status = 'maintenance requise'",
      columns: ["name"],
      rows: [{ name: "Scanner IRM" }],
      row_count: 1,
    });
    const user = userEvent.setup();
    render(<ChatWindow />);

    await screen.findByLabelText("Mode");
    await user.selectOptions(screen.getByLabelText("Mode"), "live");

    expect(screen.queryByLabelText("Portée")).not.toBeInTheDocument();
    expect(screen.getByText(/lecture seule/)).toBeInTheDocument();

    await user.type(screen.getByPlaceholderText(/Écrire une question/), "test{Enter}");

    expect(await screen.findByText("Le Scanner IRM nécessite une maintenance.")).toBeInTheDocument();
    expect(api.askLive).toHaveBeenCalledWith("test");
    expect(api.askStream).not.toHaveBeenCalled();
  });
});
