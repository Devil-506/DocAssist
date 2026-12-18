import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StatusBar } from "../StatusBar";
import * as api from "../../lib/api";

vi.mock("../../lib/api", () => ({
  checkHealth: vi.fn(),
  getApiUrl: vi.fn(() => "http://localhost:8000"),
  setApiUrl: vi.fn(),
}));

describe("StatusBar", () => {
  beforeEach(() => {
    vi.mocked(api.checkHealth).mockReset();
    vi.mocked(api.setApiUrl).mockReset();
  });

  it("shows a checking state before the health check resolves", () => {
    vi.mocked(api.checkHealth).mockReturnValue(new Promise(() => {}));
    render(<StatusBar onLogout={vi.fn()} />);
    expect(screen.getByText("vérification")).toBeInTheDocument();
  });

  it("shows connected once the health check succeeds", async () => {
    vi.mocked(api.checkHealth).mockResolvedValue(true);
    render(<StatusBar onLogout={vi.fn()} />);
    expect(await screen.findByText("connecté")).toBeInTheDocument();
  });

  it("shows inaccessible when the health check fails", async () => {
    vi.mocked(api.checkHealth).mockResolvedValue(false);
    render(<StatusBar onLogout={vi.fn()} />);
    expect(await screen.findByText("inaccessible")).toBeInTheDocument();
  });

  it("calls onLogout when the déconnexion button is clicked", async () => {
    vi.mocked(api.checkHealth).mockResolvedValue(true);
    const onLogout = vi.fn();
    const user = userEvent.setup();
    render(<StatusBar onLogout={onLogout} />);

    await user.click(screen.getByText("déconnexion"));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it("toggles the config panel open and closed", async () => {
    vi.mocked(api.checkHealth).mockResolvedValue(true);
    const user = userEvent.setup();
    render(<StatusBar onLogout={vi.fn()} />);

    expect(screen.queryByLabelText("Adresse API")).not.toBeInTheDocument();

    await user.click(screen.getByText("configurer"));
    expect(screen.getByLabelText("Adresse API")).toBeInTheDocument();
    expect(screen.getByText("fermer")).toBeInTheDocument();

    await user.click(screen.getByText("fermer"));
    expect(screen.queryByLabelText("Adresse API")).not.toBeInTheDocument();
  });

  it("saves the API URL and re-checks health on blur", async () => {
    vi.mocked(api.checkHealth).mockResolvedValue(true);
    const user = userEvent.setup();
    render(<StatusBar onLogout={vi.fn()} />);

    await user.click(screen.getByText("configurer"));
    const input = screen.getByLabelText("Adresse API");
    await user.clear(input);
    await user.type(input, "http://example.com:9000");
    await user.tab();

    await waitFor(() => expect(api.setApiUrl).toHaveBeenCalledWith("http://example.com:9000"));
  });
});
