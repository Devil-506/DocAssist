import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ChatBubble } from "../ChatBubble";

describe("ChatBubble - basic rendering", () => {
  it("renders a user message", () => {
    render(<ChatBubble role="user" text="How many vacation days?" />);
    expect(screen.getByText("How many vacation days?")).toBeInTheDocument();
  });

  it("shows a pending indicator instead of text while pending", () => {
    render(<ChatBubble role="assistant" text="" status="pending" />);
    expect(screen.getByText(/Recherche en cours/)).toBeInTheDocument();
  });

  it("renders the answer text once done", () => {
    render(<ChatBubble role="assistant" text="You get 25 days." status="done" />);
    expect(screen.getByText("You get 25 days.")).toBeInTheDocument();
  });

  it("applies the error class and still shows the message on error status", () => {
    const { container } = render(
      <ChatBubble role="assistant" text="Échec de la requête" status="error" />,
    );
    expect(container.querySelector(".bubble.error")).toBeInTheDocument();
    expect(screen.getByText("Échec de la requête")).toBeInTheDocument();
  });
});

describe("ChatBubble - sources and excerpt preview", () => {
  const sources = [
    { source: "policy.md", page: null, excerpt: "Employees may work remotely up to 3 days" },
    { source: "handbook.pdf", page: 4, excerpt: "See section 4.2 for details" },
  ];

  it("renders one clickable tag per source, closed by default", () => {
    render(<ChatBubble role="assistant" text="answer" status="done" sources={sources} />);
    expect(screen.getByText("policy.md")).toBeInTheDocument();
    expect(screen.getByText(/handbook.pdf, p.4/)).toBeInTheDocument();
    expect(screen.queryByText(/Employees may work remotely/)).not.toBeInTheDocument();
  });

  it("reveals the excerpt for the clicked source only", async () => {
    const user = userEvent.setup();
    render(<ChatBubble role="assistant" text="answer" status="done" sources={sources} />);

    await user.click(screen.getByText("policy.md"));
    expect(screen.getByText(/Employees may work remotely/)).toBeInTheDocument();
    expect(screen.queryByText(/See section 4.2/)).not.toBeInTheDocument();
  });

  it("toggles an open excerpt closed on a second click", async () => {
    const user = userEvent.setup();
    render(<ChatBubble role="assistant" text="answer" status="done" sources={sources} />);

    const tag = screen.getByText("policy.md");
    await user.click(tag);
    expect(screen.getByText(/Employees may work remotely/)).toBeInTheDocument();
    await user.click(tag);
    expect(screen.queryByText(/Employees may work remotely/)).not.toBeInTheDocument();
  });

  it("does not render a sources panel when there are no sources", () => {
    const { container } = render(<ChatBubble role="assistant" text="answer" status="done" sources={[]} />);
    expect(container.querySelector(".sources")).not.toBeInTheDocument();
  });
});

describe("ChatBubble - live query results", () => {
  it("shows the row count and reveals SQL + table on click", async () => {
    const user = userEvent.setup();
    render(
      <ChatBubble
        role="assistant"
        text="Le Scanner IRM nécessite une maintenance."
        status="done"
        liveResult={{
          generated_sql: "SELECT name, status FROM equipment WHERE status = 'maintenance requise'",
          columns: ["name", "status"],
          rows: [{ name: "Scanner IRM", status: "maintenance requise" }],
        }}
      />,
    );

    expect(screen.getByText(/1 ligne\(s\)/)).toBeInTheDocument();
    expect(screen.queryByText(/SELECT name, status/)).not.toBeInTheDocument();

    await user.click(screen.getByText(/1 ligne\(s\)/));
    expect(screen.getByText(/SELECT name, status/)).toBeInTheDocument();
    expect(screen.getByText("Scanner IRM")).toBeInTheDocument();
  });

  it("shows a placeholder when no SQL was generated (refused query)", async () => {
    const user = userEvent.setup();
    render(
      <ChatBubble
        role="assistant"
        text="Requête refusée."
        status="done"
        liveResult={{ generated_sql: null, columns: [], rows: [] }}
      />,
    );
    await user.click(screen.getByText(/0 ligne\(s\)/));
    expect(screen.getByText(/aucune requête générée/)).toBeInTheDocument();
  });
});

describe("ChatBubble - feedback", () => {
  it("does not render feedback buttons while pending", () => {
    const { container } = render(
      <ChatBubble role="assistant" text="" status="pending" onFeedback={vi.fn()} />,
    );
    expect(container.querySelector(".feedback-row")).not.toBeInTheDocument();
  });

  it("does not render feedback buttons without an onFeedback callback", () => {
    const { container } = render(<ChatBubble role="assistant" text="answer" status="done" />);
    expect(container.querySelector(".feedback-row")).not.toBeInTheDocument();
  });

  it("calls onFeedback with 'up' or 'down' when clicked", async () => {
    const user = userEvent.setup();
    const onFeedback = vi.fn();
    render(<ChatBubble role="assistant" text="answer" status="done" onFeedback={onFeedback} />);

    await user.click(screen.getByLabelText("Réponse utile"));
    expect(onFeedback).toHaveBeenCalledWith("up");

    await user.click(screen.getByLabelText("Réponse pas utile"));
    expect(onFeedback).toHaveBeenCalledWith("down");
  });

  it("marks the active feedback button based on the feedback prop", () => {
    render(<ChatBubble role="assistant" text="answer" status="done" feedback="up" onFeedback={vi.fn()} />);
    expect(screen.getByLabelText("Réponse utile")).toHaveClass("active");
    expect(screen.getByLabelText("Réponse pas utile")).not.toHaveClass("active");
  });
});

describe("ChatBubble - streaming", () => {
  it("shows the partial answer with a cursor, and no feedback buttons until done", () => {
    const { container } = render(
      <ChatBubble role="assistant" text="Vous pouvez télé" status="streaming" onFeedback={() => {}} />,
    );
    expect(screen.getByText(/Vous pouvez télé/)).toBeInTheDocument();
    expect(container.querySelector(".stream-cursor")).not.toBeNull();
    expect(screen.queryByLabelText("Réponse utile")).not.toBeInTheDocument();
    expect(screen.queryByText(/Recherche en cours/)).not.toBeInTheDocument();
  });

  it("has no cursor once the answer is done", () => {
    const { container } = render(<ChatBubble role="assistant" text="Fini." status="done" />);
    expect(container.querySelector(".stream-cursor")).toBeNull();
  });
});
