import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as rtlRender, screen, waitFor } from "@testing-library/react";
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

// Sign-in reads the invitation preview through React Query.
function render(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return rtlRender(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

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
    // The field's error takes the place of its hint until it is fixed.
    expect(
      screen.getByText("Enter a password of at least 8 characters."),
    ).toBeVisible();
    expect(screen.queryByText("At least 8 characters.")).toBeNull();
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

    fireEvent.click(screen.getByRole("button", { name: "Change email" }));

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

  it("an email that already has an account says so under the field, with the form locked while it waits", async () => {
    let answer: (value: unknown) => void = () => undefined;
    mockedAuthClient.signUp.email.mockReturnValueOnce(
      new Promise((resolve) => {
        answer = resolve;
      }),
    );

    render(<SignUp />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Lena Fischer" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "lena@harborfresh.test" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "password123" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    expect(screen.getByRole("button", { name: "Creating account..." })).toBeDisabled();
    expect(screen.getByLabelText("Email")).toHaveAttribute("readonly");

    answer({ data: null, error: { code: "USER_ALREADY_EXISTS", status: 422, message: "User already exists" } });

    await waitFor(() => {
      expect(screen.getByLabelText("Email")).toHaveAccessibleDescription(
        "An account with this email already exists. Sign in instead.",
      );
    });
    expect(screen.getByLabelText("Email")).toHaveFocus();
  });

  it("forgot password answers the same for any address and offers Send again", async () => {
    mockedAuthClient.requestPasswordReset.mockResolvedValueOnce({ data: { status: true }, error: null });

    render(<ForgotPassword />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "lena@harborfresh.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "If an account exists for that email, a reset link was sent.",
    );
    expect(screen.getByRole("button", { name: "Send again" })).toBeInTheDocument();
    expect(mockedAuthClient.requestPasswordReset).toHaveBeenCalledWith({
      email: "lena@harborfresh.test",
      redirectTo: "/reset-password",
    });
  });

  it("a taken organization name says so under the field", async () => {
    mockedAuthClient.organization.create.mockResolvedValueOnce({
      data: null,
      error: { code: "ORGANIZATION_ALREADY_EXISTS", status: 400, message: "Organization already exists" },
    });

    render(<CreateOrganization />);
    fireEvent.change(screen.getByLabelText("Organization name"), { target: { value: "Harbor Fresh Foods Ltd" } });
    fireEvent.click(screen.getByRole("button", { name: "Create organization" }));

    await waitFor(() => {
      expect(screen.getByLabelText("Organization name")).toHaveAccessibleDescription(
        "An organization with this name already exists. Choose another name.",
      );
    });
    expect(mockedAuthClient.organization.setActive).not.toHaveBeenCalled();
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
