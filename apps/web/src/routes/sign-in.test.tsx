import type { ReactNode } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  signIn: vi.fn(),
  getSession: vi.fn(),
  hydrateSession: vi.fn(),
}));

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => options,
  useNavigate: () => mocks.navigate,
  Link: ({ children, to }: { children: ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}));

vi.mock("@/lib/auth", async (orig) => ({
  ...(await orig<typeof import("@/lib/auth")>()),
  authClient: {
    signIn: { email: mocks.signIn },
    getSession: mocks.getSession,
    hydrateSession: mocks.hydrateSession,
  },
}));

import { EMAIL_INVALID, SignIn } from "./sign-in";

describe("sign-in route", () => {
  beforeEach(() => {
    mocks.signIn.mockReset();
    mocks.navigate.mockReset();
    mocks.getSession.mockReset();
    mocks.hydrateSession.mockReset();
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
      expect(mocks.signIn).not.toHaveBeenCalled();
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
    expect(mocks.signIn).not.toHaveBeenCalled();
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
    expect(mocks.signIn).not.toHaveBeenCalled();
  });

  it("a rate-limited sign-in says how long to wait (#669)", async () => {
    mocks.signIn.mockImplementation(
      (
        _body: unknown,
        opts?: { onError?: (context: { response: Response }) => void },
      ) => {
        opts?.onError?.({
          response: new Response(null, {
            status: 429,
            headers: { "X-Retry-After": "7" },
          }),
        });
        return Promise.resolve({
          data: null,
          error: {
            status: 429,
            message: "Too many requests. Please try again later.",
          },
        });
      },
    );

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText(/email or identifier/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again in 7 seconds.",
    );
  });

  it("generic error shows the error message (#669)", async () => {
    mocks.signIn.mockResolvedValue({
      data: null,
      error: {
        status: 401,
        message: "Invalid email or password",
      },
    });

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText(/email or identifier/i), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "wrongpassword" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Invalid email or password",
    );
  });
});
