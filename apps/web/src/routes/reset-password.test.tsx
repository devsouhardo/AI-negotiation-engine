import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  resetPassword: vi.fn(),
  useActiveMemberRole: vi.fn(),
  useActiveOrganization: vi.fn(),
  useSession: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  search: { current: {} satisfies Record<string, string | undefined> },
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));
vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    ...options,
    useSearch: () => routerMocks.search.current,
  }),
  useNavigate: () => routerMocks.navigate,
  Link: ({
    to,
    children,
    className,
  }: {
    to: string;
    children: ReactNode;
    className?: string;
  }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { ResetPassword } from "./reset-password";

describe("reset password route", () => {
  beforeEach(() => {
    mockedAuthClient.resetPassword.mockReset();
    routerMocks.navigate.mockReset();
    routerMocks.search.current = {};
  });

  it.each(["INVALID_TOKEN", "TOKEN_EXPIRED"])(
    "a reused or expired reset link (?error=%s) says the link expired and offers only a new one",
    (error) => {
      routerMocks.search.current = { error };
      render(<ResetPassword />);

      const alert = screen.getByRole("alert");
      expect(alert).toHaveTextContent(/invalid or has expired/i);
      expect(alert).not.toHaveTextContent(/missing a token/i);

      const link = screen.getByRole("link", { name: "Request a new link" });
      expect(link).toHaveAttribute("href", "/forgot-password");

      expect(
        screen.queryByRole("button", { name: "Reset password" }),
      ).not.toBeInTheDocument();
    },
  );

  it("a tampered token rejected on submit shows the expired message with Request a new link", async () => {
    routerMocks.search.current = { token: "t" };
    mockedAuthClient.resetPassword.mockResolvedValue({
      data: null,
      error: { code: "INVALID_TOKEN", message: "Invalid token", status: 400 },
    });

    render(<ResetPassword />);

    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "secret123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/invalid or has expired/i);
    expect(alert.textContent).not.toBe("Invalid token");

    const link = screen.getByRole("link", { name: "Request a new link" });
    expect(link).toHaveAttribute("href", "/forgot-password");
  });

  it("another server error keeps its message and offers no new link", async () => {
    routerMocks.search.current = { token: "t" };
    // A non-used-link server error (not INVALID_TOKEN/TOKEN_EXPIRED): the form
    // shows the mapped fallback and must not offer "Send a new link".
    mockedAuthClient.resetPassword.mockResolvedValue({
      data: null,
      error: {
        code: "INTERNAL_SERVER_ERROR",
        message: "Something went wrong",
        status: 500,
      },
    });

    render(<ResetPassword />);

    // A valid-length password passes client validation so the request is sent.
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "newpass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Unable to reset password.",
    );
    expect(
      screen.queryByRole("link", { name: "Request a new link" }),
    ).not.toBeInTheDocument();
  });

  it("a completed reset lands on sign-in with the reset confirmation", async () => {
    routerMocks.search.current = { token: "t" };
    mockedAuthClient.resetPassword.mockResolvedValue({
      data: { status: true },
      error: null,
    });

    render(<ResetPassword />);

    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "newpass123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));

    await waitFor(() => {
      expect(routerMocks.navigate).toHaveBeenCalledWith({
        to: "/sign-in",
        search: { reset: "done" },
      });
    });
  });

  it("no token and no error still says the link is missing a token", () => {
    routerMocks.search.current = {};
    render(<ResetPassword />);

    expect(screen.getByRole("alert")).toHaveTextContent(
      "This reset link is missing a token. Request a new one.",
    );
    expect(
      screen.queryByRole("button", { name: "Reset password" }),
    ).not.toBeInTheDocument();
  });
});
