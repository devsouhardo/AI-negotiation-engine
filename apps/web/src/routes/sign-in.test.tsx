import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  useSession: vi.fn(),
  signInEmail: vi.fn(),
  sendVerificationEmail: vi.fn(),
  getSession: vi.fn(),
  hydrateSession: vi.fn(),
  signOut: vi.fn(),
  search: {
    current: {} satisfies {
      invitation?: string;
      next?: string;
      reset?: string;
    },
  },
}));

vi.mock("@/lib/auth", async (orig) => ({
  ...(await orig<typeof import("@/lib/auth")>()),
  authClient: {
    useSession: mocks.useSession,
    signIn: { email: mocks.signInEmail },
    sendVerificationEmail: mocks.sendVerificationEmail,
    getSession: mocks.getSession,
    hydrateSession: mocks.hydrateSession,
    signOut: mocks.signOut,
  },
}));

// The organization switch (bootCache) resets the API token; keep the real client and its auth listener out.
vi.mock("@/lib/apiClient", () => ({ resetSessionToken: vi.fn() }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: Record<string, unknown>) => ({
    ...options,
    useSearch: () => mocks.search.current,
  }),
  useNavigate: () => mocks.navigate,
  Link: ({
    children,
    to,
    search,
    ...props
  }: {
    children: ReactNode;
    to: string;
    search?: Record<string, unknown>;
  }) => (
    <a href={to} data-search={JSON.stringify(search)} {...props}>
      {children}
    </a>
  ),
}));

import { Route, SignIn } from "./sign-in";

describe("SignIn", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.search.current = {};
    mocks.useSession.mockReturnValue({ data: null, isPending: false });
    mocks.signInEmail.mockResolvedValue({ error: null });
    mocks.sendVerificationEmail.mockResolvedValue({
      data: { status: true },
      error: null,
    });
    mocks.getSession.mockResolvedValue({ data: { user: { id: "u1" } } });
    mocks.signOut.mockResolvedValue(undefined);
  });

  it("signed out shows the form", () => {
    mocks.useSession.mockReturnValue({ data: null, isPending: false });

    render(<SignIn />);

    expect(screen.getByLabelText("Email", { exact: true })).toBeInTheDocument();
  });

  it("signed in offers continue or sign out", () => {
    mocks.useSession.mockReturnValue({
      data: { user: { email: "owner@example.com" } },
      isPending: false,
    });

    render(<SignIn />);

    expect(screen.getByText(/Signed in as/)).toHaveTextContent(
      "Signed in as owner@example.com",
    );

    const continueButton = screen.getByRole("button", { name: "Continue" });
    fireEvent.click(continueButton);
    expect(mocks.navigate).toHaveBeenCalledWith({ to: "/" });

    const signOutButton = screen.getByRole("button", { name: "Sign out" });
    fireEvent.click(signOutButton);
    expect(mocks.signOut).toHaveBeenCalled();
  });

  // #653: Continue must not advance to the password step with a blank or
  // malformed email. #667 reworked this into an inline per-field message
  // (shown under the field, not as a role=alert banner) with focus on the field.
  it.each(["", "   ", "abc", "abc@"])(
    "Continue with a blank or malformed email stays on the email step with a field message (%j)",
    (value) => {
      render(<SignIn />);
      const emailInput = screen.getByLabelText("Email", { exact: true });
      fireEvent.change(emailInput, { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Continue" }));

      expect(emailInput).toHaveAttribute("aria-invalid", "true");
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
    const emailInput = screen.getByLabelText("Email", { exact: true });
    fireEvent.change(emailInput, {
      target: { value: "buyer@harborfresh.test" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));

    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });

  // #653: clearing the email on the password step must drop back to the email
  // step rather than submit an empty email.
  it("Sign in with the email cleared on the password step returns to the email step", () => {
    render(<SignIn />);
    const emailInput = screen.getByLabelText("Email", { exact: true });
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

    expect(emailInput).toHaveAttribute("aria-invalid", "true");
    expect(
      screen.getByRole("button", { name: "Continue" }),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText(/^password$/i)).toBeNull();
    expect(document.activeElement).toBe(emailInput);
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });

  it("a rate-limited sign-in says how long to wait (#669)", async () => {
    mocks.signInEmail.mockImplementation(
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

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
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

  it("a non-rate-limit server error shows a mapped message (#669)", async () => {
    mocks.signInEmail.mockResolvedValue({
      data: null,
      error: {
        status: 401,
        message: "Invalid email or password",
      },
    });

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "user@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "wrongpassword" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Incorrect email or password.",
    );
  });

  it("returns to next after sign-in", async () => {
    mocks.search.current = { next: "/negotiations/abc" };

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "buyer@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "secret123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(mocks.signInEmail).toHaveBeenCalledWith(
        {
          email: "buyer@example.com",
          password: "secret123",
          callbackURL: "/negotiations/abc",
        },
        expect.anything(),
      );
      expect(mocks.hydrateSession).toHaveBeenCalledWith({
        user: { id: "u1" },
      });
      expect(mocks.navigate).toHaveBeenCalledWith({
        href: "/negotiations/abc",
      });
    });
  });

  it("lands on the overview without next", async () => {
    mocks.search.current = {};

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "buyer@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "secret123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    await waitFor(() => {
      expect(mocks.signInEmail).toHaveBeenCalledWith(
        {
          email: "buyer@example.com",
          password: "secret123",
          callbackURL: "/",
        },
        expect.anything(),
      );
      expect(mocks.navigate).toHaveBeenCalledWith({ href: "/" });
    });
  });

  it("validateSearch drops an off-site next", () => {
    const validate = (
      Route as unknown as {
        validateSearch?: (search: Record<string, unknown>) => {
          next?: string;
        };
      }
    ).validateSearch;
    expect(validate).toBeDefined();
    expect(validate?.({ next: "//evil.example" })).toEqual({});
    expect(validate?.({ next: "/compare?x=1" })).toEqual({
      next: "/compare?x=1",
    });
  });

  // #666: a reset that completed sends the user here with ?reset=done.
  it("?reset=done shows the password reset confirmation", () => {
    mocks.search.current = { reset: "done" };

    render(<SignIn />);

    const status = screen.getByRole("status");
    expect(status).toHaveTextContent(/password was reset/i);
  });

  it("no reset param shows no confirmation", () => {
    mocks.search.current = {};

    render(<SignIn />);

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  // #666: an unverified account can trigger a fresh verification email, whose
  // link returns through /verify.
  it("an unverified sign-in offers Resend verification email", async () => {
    mocks.signInEmail.mockResolvedValue({
      data: null,
      error: {
        code: "EMAIL_NOT_VERIFIED",
        message: "Email not verified",
        status: 403,
      },
    });

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "buyer@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "secret123" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Verify your email first",
    );

    const resendButton = screen.getByRole("button", {
      name: "Resend verification email",
    });
    fireEvent.click(resendButton);

    expect(mocks.sendVerificationEmail).toHaveBeenCalledWith({
      email: "buyer@example.com",
      callbackURL: "/verify?checked=verified",
    });

    expect(await screen.findByRole("status")).toHaveTextContent(
      "A new verification link was sent.",
    );
  });

  it("a wrong password offers no resend", async () => {
    mocks.signInEmail.mockResolvedValue({
      data: null,
      error: {
        code: "INVALID_EMAIL_OR_PASSWORD",
        message: "Invalid email or password",
        status: 401,
      },
    });

    render(<SignIn />);

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "buyer@example.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: /continue/i }));

    fireEvent.change(screen.getByLabelText(/password/i), {
      target: { value: "wrongpass" },
    });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Incorrect email or password.",
    );
    expect(
      screen.queryByRole("button", { name: "Resend verification email" }),
    ).not.toBeInTheDocument();
  });

  it("without invitation: no invitation notice and links to sign-up with no invitation", () => {
    render(<SignIn />);

    expect(
      screen.queryByText("Sign in to accept your invitation."),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("data-search", "{}");
  });

  it("with invitation: shows invitation notice, carries invitation to sign-up, and signs in to /accept-invitation", async () => {
    mocks.search.current = { invitation: "inv-123" };

    render(<SignIn />);

    expect(
      screen.getByText("Sign in to accept your invitation."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("data-search", JSON.stringify({ invitation: "inv-123" }));

    fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
      target: { value: "user@test.com" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    fireEvent.change(screen.getByLabelText(/^password$/i), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => {
      expect(mocks.signInEmail).toHaveBeenCalledWith(
        {
          email: "user@test.com",
          password: "password123",
          callbackURL: "/accept-invitation?id=inv-123&accept=true",
        },
        expect.anything(),
      );
      expect(mocks.navigate).toHaveBeenCalledWith({
        to: "/accept-invitation",
        search: { id: "inv-123", accept: true },
      });
    });
  });

  it("validateSearch keeps both invitation and a safe next", () => {
    const validate = (
      Route as unknown as {
        validateSearch: (search: Record<string, unknown>) => unknown;
      }
    ).validateSearch;
    expect(validate({ invitation: "inv-1", next: "/compare" })).toEqual({
      invitation: "inv-1",
      next: "/compare",
    });
  });
});
