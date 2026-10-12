import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  signUpEmail: vi.fn(),
  navigate: vi.fn(),
  search: { current: {} },
}));

vi.mock("@/lib/auth", async (orig) => ({
  ...(await orig<typeof import("@/lib/auth")>()),
  authClient: { signUp: { email: mocks.signUpEmail } },
}));

// The organization switch (bootCache) resets the API token; keep the real client and its auth listener out.
vi.mock("@/lib/apiClient", () => ({ resetSessionToken: vi.fn() }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: Record<string, unknown>) => ({
    ...options,
    useSearch: () => mocks.search.current,
  }),
  Link: ({
    children,
    search,
  }: {
    children: ReactNode;
    search?: Record<string, unknown>;
  }) => <a href="#" data-search={JSON.stringify(search)}>{children}</a>,
  useNavigate: () => mocks.navigate,
}));

import { SignUp } from "./sign-up";

describe("SignUp", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.search.current = {};
  });

  it("sign-up with a blank name shows an inline error and sends nothing", async () => {
    render(<SignUp />);

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "   " } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "user@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret1234" } });

    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    // #667 shows the message inline under the field (no role=alert banner)
    // and moves focus to it.
    expect(await screen.findByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveFocus();
    expect(mocks.signUpEmail).not.toHaveBeenCalled();
  });

  it("trims whitespace from the name when sending", async () => {
    mocks.signUpEmail.mockResolvedValueOnce({ data: { user: { id: "1" } } });
    render(<SignUp />);

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "  Maya  " } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "user@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret1234" } });

    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(mocks.signUpEmail).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "Maya",
          email: "user@example.com",
          password: "secret1234",
        }),
      );
    });
  });

  it("caps name length and relies on inline validation instead of native required", () => {
    render(<SignUp />);

    // The form is noValidate with custom inline messages (#667), so native
    // `required` would be inert and is not set; maxlength still caps the name.
    expect(screen.getByLabelText("Name")).toHaveAttribute("maxlength", "100");
    expect(screen.getByRole("button", { name: "Create account" }).closest("form")).toHaveAttribute("novalidate");
  });

  // #666: the verification link must return through /verify so a used, expired
  // or tampered link lands on a page that can explain itself and resend.
  it("without invitation: callbackURL returns through /verify and navigates to /verify with email only", async () => {
    mocks.signUpEmail.mockResolvedValueOnce({ data: {} });
    render(<SignUp />);

    expect(
      screen.queryByText(
        "Create an account with the email address the invitation was sent to.",
      ),
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "data-search",
      "{}",
    );

    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "New User" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@test.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(mocks.signUpEmail).toHaveBeenCalledWith({
        name: "New User",
        email: "user@test.com",
        password: "password123",
        callbackURL: "/verify?checked=verified",
      });
      expect(mocks.navigate).toHaveBeenCalledWith({
        to: "/verify",
        search: { email: "user@test.com" },
      });
    });
  });

  it("with invitation: carries invitation to callbackURL, notice, sign-in link, and verify search", async () => {
    mocks.search.current = { invitation: "inv-123" };
    mocks.signUpEmail.mockResolvedValueOnce({ data: {} });
    render(<SignUp />);

    expect(
      screen.getByText(
        "Create an account with the email address the invitation was sent to.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "data-search",
      JSON.stringify({ invitation: "inv-123" }),
    );

    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "New User" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@test.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(mocks.signUpEmail).toHaveBeenCalledWith({
        name: "New User",
        email: "user@test.com",
        password: "password123",
        callbackURL: "/accept-invitation?id=inv-123&accept=true",
      });
      expect(mocks.navigate).toHaveBeenCalledWith({
        to: "/verify",
        search: { email: "user@test.com", invitation: "inv-123" },
      });
    });
  });

  // #666 + #711: without an invitation, verification returns through /verify
  // and carries `next` so the signed-in user is forwarded after verifying.
  it("with next: callbackURL returns through /verify with next and verify search carries next", async () => {
    mocks.search.current = { next: "/policy" };
    mocks.signUpEmail.mockResolvedValueOnce({ data: {} });
    render(<SignUp />);

    fireEvent.change(screen.getByLabelText("Name"), {
      target: { value: "New User" },
    });
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "user@test.com" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "password123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(mocks.signUpEmail).toHaveBeenCalledWith(
        expect.objectContaining({
          callbackURL: "/verify?checked=verified&next=%2Fpolicy",
        }),
      );
      expect(mocks.navigate).toHaveBeenCalledWith({
        to: "/verify",
        search: { email: "user@test.com", next: "/policy" },
      });
    });
  });
});
