import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  sendVerificationEmail: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  search: { current: {} },
}));

vi.mock("@/lib/auth", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/auth")>()),
  authClient: mockedAuthClient,
}));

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
    children: React.ReactNode;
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

describe("Verify route", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    routerMocks.search.current = {};
  });

  it("without invitation: resends with callbackURL / and links to bare sign-in", async () => {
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
        callbackURL: "/",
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
        callbackURL: "/policy",
      });
    });
  });
});
