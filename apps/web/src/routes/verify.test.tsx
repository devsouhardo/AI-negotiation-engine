import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  sendVerificationEmail: vi.fn(),
  useSession: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  search: { current: {} satisfies Record<string, string | undefined> },
}));

vi.mock("@/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/auth")>()),
  authClient: mockedAuthClient,
}));

// The organization switch (bootCache) resets the API token; keep the real client and its auth listener out.
vi.mock("@/lib/apiClient", () => ({ resetSessionToken: vi.fn() }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: unknown) => ({
    ...(opts as object),
    useSearch: () => routerMocks.search.current,
  }),
  Link: ({
    to,
    search,
    children,
    ...props
  }: {
    to: string;
    search?: Record<string, unknown>;
    children: ReactNode;
  }) => {
    const searchStr =
      search && Object.keys(search).length > 0
        ? "?" +
          new URLSearchParams(search as Record<string, string>).toString()
        : "";
    return (
      <a href={`${to}${searchStr}`} {...props}>
        {children}
      </a>
    );
  },
  useNavigate: () => routerMocks.navigate,
}));

import { Verify } from "./verify";

describe("verify route", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });
    routerMocks.search.current = {};
  });

  // #666: a used, expired or tampered verification link lands here with
  // ?error=<code> and must explain itself and offer to resend.
  it.each(["TOKEN_EXPIRED", "INVALID_TOKEN"])(
    "an expired or invalid verification link (?error=%s) says so and offers Send a new link",
    (error) => {
      routerMocks.search.current = { error };
      mockedAuthClient.sendVerificationEmail.mockResolvedValue({
        data: { status: true },
        error: null,
      });

      render(<Verify />);

      const alert = screen.getByRole("alert");
      expect(alert).toHaveTextContent(/expired or was already used/i);

      const button = screen.getByRole("button", { name: "Send a new link" });
      fireEvent.change(screen.getByLabelText("Email"), {
        target: { value: "user@example.com" },
      });
      fireEvent.click(button);

      expect(mockedAuthClient.sendVerificationEmail).toHaveBeenCalledWith({
        email: "user@example.com",
        callbackURL: "/verify?checked=verified",
      });
      expect(routerMocks.navigate).not.toHaveBeenCalled();
    },
  );

  // #666: following a fresh link signs the user in and returns here with
  // ?checked=verified; a signed-in load forwards on to the app.
  it("a followed link that signed the user in continues to the app", () => {
    routerMocks.search.current = { checked: "verified" };
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { id: "u-1" } },
      isPending: false,
    });

    render(<Verify />);

    expect(routerMocks.navigate).toHaveBeenCalledWith({
      href: "/",
      replace: true,
    });
  });

  it("a followed link that signed the user in continues to the carried next", () => {
    routerMocks.search.current = { checked: "verified", next: "/policy" };
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { id: "u-1" } },
      isPending: false,
    });

    render(<Verify />);

    expect(routerMocks.navigate).toHaveBeenCalledWith({
      href: "/policy",
      replace: true,
    });
  });

  it("an already verified link in a signed-out browser says verified and links to sign in", () => {
    routerMocks.search.current = { checked: "verified" };
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });

    render(<Verify />);

    expect(document.body.textContent).toMatch(/email is verified/i);
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      "/sign-in",
    );
    expect(
      screen.queryByRole("button", { name: /resend/i }),
    ).not.toBeInTheDocument();
  });

  it("after sign-up it names the address the link went to and offers a resend", async () => {
    routerMocks.search.current = { email: "a@b.test" };
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });
    mockedAuthClient.sendVerificationEmail.mockResolvedValueOnce({ data: {}, error: null });

    render(<Verify />);

    expect(document.body.textContent).toContain("We sent a link to a@b.test. Open it to finish.");
    expect(screen.queryByLabelText("Email")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Resend verification email" }));
    expect(await screen.findByRole("status")).toHaveTextContent("A new verification link was sent.");
  });

  // #711 + #666: without an invitation, a resend returns through /verify
  // (?checked=verified) and the footer links to a bare sign-in.
  it("without invitation: resends with callbackURL /verify and links to bare sign-in", async () => {
    routerMocks.search.current = { email: "user@test.com" };
    mockedAuthClient.sendVerificationEmail.mockResolvedValueOnce({
      data: {},
      error: null,
    });

    render(<Verify />);

    const returnLink = screen.getByRole("link", { name: "Return to sign in" });
    expect(returnLink).toHaveAttribute("href", "/sign-in");

    fireEvent.click(
      screen.getByRole("button", { name: "Resend verification email" }),
    );

    await waitFor(() => {
      expect(mockedAuthClient.sendVerificationEmail).toHaveBeenCalledWith({
        email: "user@test.com",
        callbackURL: "/verify?checked=verified",
      });
    });
  });

  it("with invitation: resends with invitation callbackURL and links to sign-in with invitation param", async () => {
    routerMocks.search.current = {
      email: "user@test.com",
      invitation: "inv-123",
    };
    mockedAuthClient.sendVerificationEmail.mockResolvedValueOnce({
      data: {},
      error: null,
    });

    render(<Verify />);

    const returnLink = screen.getByRole("link", { name: "Return to sign in" });
    expect(returnLink).toHaveAttribute("href", "/sign-in?invitation=inv-123");

    fireEvent.click(
      screen.getByRole("button", { name: "Resend verification email" }),
    );

    await waitFor(() => {
      expect(mockedAuthClient.sendVerificationEmail).toHaveBeenCalledWith({
        email: "user@test.com",
        callbackURL: "/accept-invitation?id=inv-123&accept=true",
      });
    });
  });

  // #711 + #666: with a next, a resend returns through /verify carrying next.
  it("with next: resends with next callbackURL and links to sign-in with next", async () => {
    routerMocks.search.current = {
      email: "user@test.com",
      next: "/policy",
    };
    mockedAuthClient.sendVerificationEmail.mockResolvedValueOnce({
      data: {},
      error: null,
    });

    render(<Verify />);

    expect(
      screen.getByRole("link", { name: "Return to sign in" }),
    ).toHaveAttribute("href", "/sign-in?next=%2Fpolicy");

    fireEvent.click(
      screen.getByRole("button", { name: "Resend verification email" }),
    );

    await waitFor(() => {
      expect(mockedAuthClient.sendVerificationEmail).toHaveBeenCalledWith({
        email: "user@test.com",
        callbackURL: "/verify?checked=verified&next=%2Fpolicy",
      });
    });
  });
});
