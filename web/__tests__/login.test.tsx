import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
}));

const login = vi.fn();
const register = vi.fn();
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ...actual,
    api: { login: (...args: unknown[]) => login(...args), register: (...args: unknown[]) => register(...args) },
    saveTokens: vi.fn(),
  };
});

import LoginPage from "@/app/login/page";

describe("login page", () => {
  beforeEach(() => {
    login.mockReset();
    register.mockReset();
  });

  it("renders the sign-in form with a submit control", () => {
    render(<LoginPage />);
    expect(screen.getByRole("heading", { name: /sign in/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/email/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/password/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /sign in/i })).toBeInTheDocument();
  });

  it("switches to registration and shows the password policy", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);
    await user.click(screen.getByText(/no account yet\? register/i));
    expect(screen.getByRole("heading", { name: /create the first account/i })).toBeInTheDocument();
    expect(screen.getByText(/at least 10 characters/i)).toBeInTheDocument();
  });

  it("shows the server error message when the API rejects the login", async () => {
    const user = userEvent.setup();
    login.mockRejectedValue(new Error("invalid email or password"));
    render(<LoginPage />);
    await user.type(screen.getByLabelText(/email/i), "admin@example.com");
    await user.type(screen.getByLabelText(/password/i), "Sup3rSecret!pass");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => {
      expect(screen.getByText(/invalid email or password/i)).toBeInTheDocument();
    });
  });

  it("submits the credentials to the API", async () => {
    const user = userEvent.setup();
    login.mockResolvedValue({
      access_token: "a",
      refresh_token: "r",
      user: { email: "admin@example.com" },
    });
    render(<LoginPage />);
    await user.type(screen.getByLabelText(/email/i), "admin@example.com");
    await user.type(screen.getByLabelText(/password/i), "Sup3rSecret!pass");
    await user.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => {
      expect(login).toHaveBeenCalledWith("admin@example.com", "Sup3rSecret!pass");
    });
  });
});
