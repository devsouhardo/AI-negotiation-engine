import type { ReactNode } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ signInEmail: vi.fn(), navigate: vi.fn() }));

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => options,
  useNavigate: () => mocks.navigate,
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
}));

vi.mock("@/lib/auth", () => ({
  authClient: {
    signIn: { email: mocks.signInEmail },
    getSession: vi.fn(),
    hydrateSession: vi.fn(),
  },
  authErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

import { EMAIL_INVALID, SignIn } from "./sign-in";

describe("sign-in route", () => {
  beforeEach(() => {
    mocks.signInEmail.mockReset();
    mocks.navigate.mockReset();
  });

  it.each(["", "   ", "abc", "abc@"])(
    "Continue with a blank or malformed email stays on the email step with a message (%j)",
    (value) => {
      render(<SignIn />);
      const emailInput = screen.getByLabelText(/email or identifier/i);
      fireEvent.change(emailInput, { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Continue" }));

      expect(screen.getByRole("alert")).toHaveTextContent(EMAIL_INVALID);
      expect(screen.queryByLabelText(/^password$/i)).toBeNull();
      expect(
        screen.getByRole("button", { name: "Continue" }),
      ).toBeInTheDocument();
      expect(document.activeElement).toBe(emailInput);
      expect(mocks.signInEmail).not.toHaveBeenCalled();
    },
  );

  it("Continue with a well-formed email moves to the password step", () => {
    render(<SignIn />);
    const emailInput = screen.getByLabelText(/email or identifier/i);
    fireEvent.change(emailInput, {
      target: { value: "buyer@harborfresh.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });

  it("Sign in with the email cleared on the password step returns to the email step with a message", () => {
    render(<SignIn />);
    const emailInput = screen.getByLabelText(/email or identifier/i);
    fireEvent.change(emailInput, {
      target: { value: "buyer@harborfresh.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();

    fireEvent.change(emailInput, { target: { value: "" } });
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "secret123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(screen.getByRole("alert")).toHaveTextContent(EMAIL_INVALID);
    expect(
      screen.getByRole("button", { name: "Continue" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/^password$/i)).toBeNull();
    expect(document.activeElement).toBe(emailInput);
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });
});
