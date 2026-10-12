import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  signIn: { email: vi.fn() },
  signUp: { email: vi.fn() },
  organization: { create: vi.fn(), setActive: vi.fn() },
  resetPassword: vi.fn(),
  requestPasswordReset: vi.fn(),
  sendVerificationEmail: vi.fn(),
  getSession: vi.fn().mockResolvedValue({ data: null }),
  hydrateSession: vi.fn(),
  useSession: vi.fn(() => ({ data: null, isPending: false })),
  useActiveOrganization: vi.fn(() => ({ data: null, isPending: false })),
  useActiveMemberRole: vi.fn(() => ({ data: null, isPending: false })),
}));

const router = vi.hoisted(() => ({
  navigate: vi.fn(),
  search: { current: {} },
}));

vi.mock("better-auth/client/plugins", () => ({
  jwtClient: vi.fn(),
  organizationClient: vi.fn(),
}));

vi.mock("better-auth/react", () => ({
  createAuthClient: vi.fn(() => mockedAuthClient),
}));

// The organization switch (bootCache) resets the API token; keep the real client and its auth listener out.
vi.mock("@/lib/apiClient", () => ({ resetSessionToken: vi.fn() }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: {
    component: React.ComponentType;
    validateSearch?: (search: Record<string, unknown>) => unknown;
  }) => ({
    ...options,
    useSearch: () => router.search.current,
  }),
  Link: ({
    children,
    to,
    className,
  }: {
    children: ReactNode;
    to: string;
    className?: string;
  }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
  useNavigate: () => router.navigate,
}));

import { CreateOrganization } from "./create-organization";
import { ForgotPassword } from "./forgot-password";
import { ResetPassword } from "./reset-password";
import { SignIn } from "./sign-in";
import { SignUp } from "./sign-up";
import { Verify } from "./verify";

describe("auth forms client validation and focus", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    router.search.current = {};
    document.body.innerHTML = "";
  });

  it("blank sign-up submit shows field messages without brackets", () => {
    render(<SignUp />);
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(screen.getByText("Enter your name.")).toBeVisible();
    expect(screen.getByText("Enter your email address.")).toBeVisible();
    expect(
      screen.getByText("Enter a password of at least 8 characters."),
    ).toBeVisible();
    expect(screen.getByText("At least 8 characters.")).toBeVisible();
    expect(document.body.textContent).not.toContain("[");
    expect(document.body.textContent).not.toContain("body.");
    expect(mockedAuthClient.signUp.email).not.toHaveBeenCalled();

    const nameInput = screen.getByLabelText("Name");
    expect(nameInput).toHaveFocus();
    expect(nameInput).toHaveAttribute("aria-invalid", "true");
  });

  it("blank create-organization submit shows a field message without brackets", () => {
    render(<CreateOrganization />);
    fireEvent.click(screen.getByRole("button", { name: "Create organization" }));

    expect(screen.getByText("Enter an organization name.")).toBeVisible();
    expect(document.body.textContent).not.toContain("[");
    expect(mockedAuthClient.organization.create).not.toHaveBeenCalled();

    const nameInput = screen.getByLabelText("Organization name");
    expect(nameInput).toHaveFocus();
    expect(nameInput).toHaveAttribute("aria-invalid", "true");
  });

  it("a server validation error never shows raw validator text", async () => {
    mockedAuthClient.signUp.email.mockResolvedValueOnce({
      data: null,
      error: {
        code: "VALIDATION_ERROR",
        status: 400,
        message:
          "[body.email] invalid email address; [body.password] too small: expected string to have >=1 characters",
      },
    });

    render(<SignUp />);
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Test User" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "test@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("Unable to create account");
    expect(document.body.textContent).not.toContain("[body.");
  });

  it("short password states the minimum on sign-up and reset", async () => {
    const { unmount } = render(<SignUp />);
    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "Test User" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "test@example.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "short" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(screen.getByText("Use at least 8 characters.")).toBeVisible();
    expect(mockedAuthClient.signUp.email).not.toHaveBeenCalled();
    unmount();

    router.search.current = { token: "valid-token" };
    mockedAuthClient.resetPassword.mockResolvedValueOnce({
      data: null,
      error: {
        code: "PASSWORD_TOO_SHORT",
        status: 400,
        message: "Password too short",
      },
    });

    render(<ResetPassword />);
    fireEvent.change(screen.getByLabelText("New password"), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Reset password" }));

    expect(await screen.findByText("Use at least 8 characters.")).toBeVisible();
    expect(document.body.textContent).not.toContain("Password too short");
  });

  it("focus moves to password after Continue", async () => {
    render(<SignIn />);
    expect(screen.getByLabelText("Email")).toHaveFocus();

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Password")).toHaveFocus();
    });

    fireEvent.click(screen.getByRole("button", { name: "Back" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Email")).toHaveFocus();
    });
  });

  it("blank Continue on sign-in stays on the email step with a field message", () => {
    render(<SignIn />);
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByText("Enter your email address.")).toBeVisible();
    expect(screen.queryByLabelText("Password")).toBeNull();
    expect(screen.getByLabelText("Email")).toHaveFocus();
  });

  it("sign-in labels the field Email", () => {
    render(<SignIn />);
    expect(screen.getByLabelText("Email", { exact: true })).toBeVisible();
    expect(screen.queryByText(/identifier/i)).toBeNull();
  });

  it.each([
    {
      name: "ForgotPassword",
      component: ForgotPassword,
      label: "Email",
      setup: () => {},
    },
    {
      name: "ResetPassword",
      component: ResetPassword,
      label: "New password",
      setup: () => {
        router.search.current = { token: "token-abc" };
      },
    },
    {
      name: "CreateOrganization",
      component: CreateOrganization,
      label: "Organization name",
      setup: () => {},
    },
    {
      name: "SignUp",
      component: SignUp,
      label: "Name",
      setup: () => {},
    },
    {
      name: "Verify",
      component: Verify,
      label: "Email",
      setup: () => {},
    },
  ])(
    "every auth screen focuses its first field on load: $name",
    ({ component: Component, label, setup }) => {
      setup();
      render(<Component />);
      expect(screen.getByLabelText(label)).toHaveFocus();
    },
  );
});
