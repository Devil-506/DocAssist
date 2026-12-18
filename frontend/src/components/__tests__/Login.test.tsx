import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Login } from "../Login";
import * as api from "../../lib/api";

vi.mock("../../lib/api", () => ({
  login: vi.fn(),
}));

describe("Login", () => {
  beforeEach(() => {
    vi.mocked(api.login).mockReset();
  });

  it("disables the submit button until a password is entered", () => {
    render(<Login onSuccess={vi.fn()} />);
    expect(screen.getByRole("button", { name: /se connecter/i })).toBeDisabled();
  });

  it("enables submit once a password is typed", async () => {
    const user = userEvent.setup();
    render(<Login onSuccess={vi.fn()} />);
    await user.type(screen.getByPlaceholderText("Mot de passe"), "x");
    expect(screen.getByRole("button", { name: /se connecter/i })).toBeEnabled();
  });

  it("calls login() with the entered password and onSuccess on success", async () => {
    vi.mocked(api.login).mockResolvedValueOnce(undefined);
    const onSuccess = vi.fn();
    const user = userEvent.setup();
    render(<Login onSuccess={onSuccess} />);

    await user.type(screen.getByPlaceholderText("Mot de passe"), "mts2026");
    await user.click(screen.getByRole("button", { name: /se connecter/i }));

    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
    expect(api.login).toHaveBeenCalledWith("mts2026");
  });

  it("shows the server's error message and does NOT call onSuccess on failure", async () => {
    vi.mocked(api.login).mockRejectedValueOnce(new Error("Mot de passe incorrect"));
    const onSuccess = vi.fn();
    const user = userEvent.setup();
    render(<Login onSuccess={onSuccess} />);

    await user.type(screen.getByPlaceholderText("Mot de passe"), "wrong");
    await user.click(screen.getByRole("button", { name: /se connecter/i }));

    expect(await screen.findByText("Mot de passe incorrect")).toBeInTheDocument();
    expect(onSuccess).not.toHaveBeenCalled();
  });

  it("shows a busy state while the request is in flight", async () => {
    let resolveLogin: () => void = () => {};
    vi.mocked(api.login).mockReturnValueOnce(
      new Promise((resolve) => {
        resolveLogin = () => resolve(undefined);
      }),
    );
    const onSuccess = vi.fn();
    const user = userEvent.setup();
    render(<Login onSuccess={onSuccess} />);

    await user.type(screen.getByPlaceholderText("Mot de passe"), "x");
    await user.click(screen.getByRole("button", { name: /se connecter/i }));

    expect(screen.getByRole("button", { name: /connexion…/i })).toBeDisabled();

    resolveLogin();
    await waitFor(() => expect(onSuccess).toHaveBeenCalledOnce());
  });
});
