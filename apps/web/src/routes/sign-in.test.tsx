import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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

function renderSignIn() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SignIn />
    </QueryClientProvider>,
  );
}

function toPasswordStep(email = "buyer@example.com"): void {
  fireEvent.change(screen.getByLabelText("Email", { exact: true }), {
    target: { value: email },
  });
  fireEvent.click(screen.getByRole("button", { name: "Continue" }));
}

function submitPassword(password = "secret123"): void {
  fireEvent.change(screen.getByLabelText(/^password$/i), {
    target: { value: password },
  });
  fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
}

function signInFails(error: { code?: string; message: string; status: number }): void {
  mocks.signInEmail.mockResolvedValue({ data: null, error });
}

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
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 404 }));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("signed out shows the email step and what APRON does", () => {
    renderSignIn();

    expect(screen.getByLabelText("Email", { exact: true })).toBeInTheDocument();
    expect(screen.getByText("From a supplier email to a proven saving")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringContaining("Bring in"),
      expect.stringContaining("Check"),
      expect.stringContaining("Find"),
      expect.stringContaining("Negotiate"),
      expect.stringContaining("Approve"),
      expect.stringContaining("Prove"),
    ]);
    expect(document.body.textContent).toContain("APRON never sends email.");
    expect(globalThis.fetch).not.toHaveBeenCalled();
  });

  it("signed in offers Continue to Home or sign out", async () => {
    mocks.useSession.mockReturnValue({
      data: { user: { email: "owner@example.com" } },
      isPending: false,
    });

    renderSignIn();

    expect(screen.getByRole("heading", { name: "Signed in" })).toBeInTheDocument();
    expect(screen.getByText(/Signed in as/)).toHaveTextContent(
      "Signed in as owner@example.com",
    );
    expect(screen.getByRole("link", { name: "Continue to Home" })).toHaveAttribute("href", "/");

    fireEvent.click(screen.getByRole("button", { name: "Sign out" }));
    await waitFor(() => {
      expect(mocks.signOut).toHaveBeenCalled();
    });
  });

  // #653: Continue must not advance to the password step with a blank or
  // malformed email. #667 reworked this into an inline per-field message
  // (shown under the field, not as a role=alert banner) with focus on the field.
  it.each([
    ["", "Enter your email address."],
    ["   ", "Enter your email address."],
    ["abc", "Enter a valid email address, like name@company.com."],
    ["abc@", "Enter a valid email address, like name@company.com."],
  ])(
    "Continue with a blank or malformed email (%j) stays on the email step with a field message",
    (value, message) => {
      renderSignIn();
      const emailInput = screen.getByLabelText("Email", { exact: true });
      fireEvent.change(emailInput, { target: { value } });
      fireEvent.click(screen.getByRole("button", { name: "Continue" }));

      expect(emailInput).toHaveAttribute("aria-invalid", "true");
      expect(emailInput).toHaveAccessibleDescription(message);
      expect(screen.queryByLabelText(/^password$/i)).toBeNull();
      expect(document.activeElement).toBe(emailInput);
      expect(mocks.signInEmail).not.toHaveBeenCalled();
    },
  );

  it("Continue with a well-formed email shows the address and asks for the password", () => {
    renderSignIn();
    toPasswordStep("buyer@harborfresh.test");

    expect(screen.getByText("buyer@harborfresh.test")).toBeInTheDocument();
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute(
      "href",
      "/forgot-password",
    );
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });

  it("a blank password says so under the field", () => {
    renderSignIn();
    toPasswordStep();
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(screen.getByLabelText(/^password$/i)).toHaveAccessibleDescription("Enter your password.");
    expect(mocks.signInEmail).not.toHaveBeenCalled();
  });

  it("Change returns to the email step with the address kept", async () => {
    renderSignIn();
    toPasswordStep("buyer@harborfresh.test");

    fireEvent.click(screen.getByRole("button", { name: "Change email" }));

    const emailInput = screen.getByLabelText("Email", { exact: true });
    expect(emailInput).toHaveValue("buyer@harborfresh.test");
    expect(screen.queryByLabelText(/^password$/i)).toBeNull();
    await waitFor(() => {
      expect(emailInput).toHaveFocus();
    });
  });

  it("while signing in the button says so and the password is locked", async () => {
    let finish: (value: { error: null }) => void = () => undefined;
    mocks.signInEmail.mockReturnValue(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    renderSignIn();
    toPasswordStep();
    submitPassword();

    expect(await screen.findByRole("button", { name: "Signing in..." })).toBeDisabled();
    expect(screen.getByLabelText(/^password$/i)).toHaveAttribute("readonly");
    await act(async () => {
      finish({ error: null });
      await Promise.resolve();
    });
  });

  it("a rate-limited sign-in says how long to wait and the button counts it down (#669)", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, toFake: ["setInterval", "clearInterval", "Date"] });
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

    renderSignIn();
    toPasswordStep("user@example.com");
    submitPassword("password123");

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Too many attempts. Try again in 7 seconds.",
    );
    expect(screen.getByRole("button", { name: "Sign in in 7 s" })).toBeDisabled();

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    expect(screen.getByRole("button", { name: "Sign in in 4 s" })).toBeDisabled();

    act(() => {
      vi.advanceTimersByTime(4000);
    });
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("a rate limit without a usable wait keeps the button and says try later", async () => {
    mocks.signInEmail.mockResolvedValue({
      data: null,
      error: { status: 429, message: "Too many requests." },
    });

    renderSignIn();
    toPasswordStep();
    submitPassword();

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts. Try again later.");
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("a wrong password says so above the field, clears it and focuses it (#669)", async () => {
    signInFails({ code: "INVALID_EMAIL_OR_PASSWORD", message: "Invalid email or password", status: 401 });

    renderSignIn();
    toPasswordStep();
    submitPassword("wrongpass");

    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    const passwordInput = screen.getByLabelText(/^password$/i);
    expect(passwordInput).toHaveValue("");
    await waitFor(() => {
      expect(passwordInput).toHaveFocus();
    });
    expect(
      screen.queryByRole("button", { name: "Resend verification email" }),
    ).not.toBeInTheDocument();
  });

  it("a non-rate-limit server error shows a mapped message (#669)", async () => {
    signInFails({ message: "Invalid email or password", status: 401 });

    renderSignIn();
    toPasswordStep();
    submitPassword();

    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
  });

  it("returns to next after sign-in", async () => {
    mocks.search.current = { next: "/negotiations/abc" };

    renderSignIn();
    toPasswordStep();
    submitPassword();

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

  it("lands on Home without next", async () => {
    renderSignIn();
    toPasswordStep();
    submitPassword();

    await waitFor(() => {
      expect(mocks.signInEmail).toHaveBeenCalledWith(
        { email: "buyer@example.com", password: "secret123", callbackURL: "/" },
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
  it("?reset=done shows the green reset note until the next action", () => {
    mocks.search.current = { reset: "done" };

    renderSignIn();

    expect(screen.getByRole("status")).toHaveTextContent(/password was reset/i);
    toPasswordStep();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("no reset param shows no confirmation", () => {
    renderSignIn();

    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  // #666: an unverified account can trigger a fresh verification email, whose
  // link returns through /verify.
  it("an unverified sign-in puts Resend verification email under the message", async () => {
    signInFails({ code: "EMAIL_NOT_VERIFIED", message: "Email not verified", status: 403 });

    renderSignIn();
    toPasswordStep();
    submitPassword();

    expect(await screen.findByRole("alert")).toHaveTextContent("Verify your email first");
    expect(screen.queryByLabelText(/^password$/i)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Resend verification email" }));

    expect(mocks.sendVerificationEmail).toHaveBeenCalledWith({
      email: "buyer@example.com",
      callbackURL: "/verify?checked=verified",
    });
    expect(await screen.findByRole("status")).toHaveTextContent(
      "A new verification link was sent.",
    );
  });

  it("without invitation: no invitation notice and links to sign-up with no invitation", () => {
    renderSignIn();

    expect(
      screen.queryByText("Sign in to accept your invitation."),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("data-search", "{}");
  });

  it("with invitation: names the organization, carries the invitation to sign-up, and signs in to /accept-invitation", async () => {
    mocks.search.current = { invitation: "inv-123" };
    vi.mocked(globalThis.fetch).mockResolvedValue(
      new Response(
        JSON.stringify({ organizationName: "Harbor Fresh Foods Ltd", inviterEmail: "admin@harborfresh.test", role: "member" }),
        { status: 200 },
      ),
    );

    renderSignIn();

    expect(screen.getByText("Sign in to accept your invitation.")).toBeInTheDocument();
    expect(await screen.findByText("You are joining")).toBeInTheDocument();
    expect(screen.getByText("Harbor Fresh Foods Ltd")).toBeInTheDocument();
    expect(globalThis.fetch).toHaveBeenCalledWith("/api/auth/invitation-preview?id=inv-123");
    expect(
      screen.getByRole("link", { name: "Create an account" }),
    ).toHaveAttribute("data-search", JSON.stringify({ invitation: "inv-123" }));

    toPasswordStep("user@test.com");
    submitPassword("password123");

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

  it("with an invitation the preview cannot read, the page works without the organization", async () => {
    mocks.search.current = { invitation: "inv-123" };
    vi.mocked(globalThis.fetch).mockRejectedValue(new TypeError("Failed to fetch"));

    renderSignIn();

    await waitFor(() => {
      expect(globalThis.fetch).toHaveBeenCalled();
    });
    expect(screen.getByText("Sign in to accept your invitation.")).toBeInTheDocument();
    expect(screen.queryByText("You are joining")).toBeNull();
    expect(screen.getByText("From a supplier email to a proven saving")).toBeInTheDocument();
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
