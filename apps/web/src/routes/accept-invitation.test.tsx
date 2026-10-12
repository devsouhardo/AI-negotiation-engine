import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { StrictMode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  useSession: vi.fn(),
  organization: {
    getInvitation: vi.fn(),
    acceptInvitation: vi.fn(),
    setActive: vi.fn(),
  },
  signOut: vi.fn(),
}));

const routerMocks = vi.hoisted(() => ({
  navigate: vi.fn(),
  search: { current: {} },
}));

vi.mock("@/lib/auth", () => ({
  authClient: mockedAuthClient,
  authErrorMessage: (err: unknown, fallback: string) => {
    if (
      typeof err === "object" &&
      err !== null &&
      "message" in err &&
      typeof (err as { message?: string }).message === "string"
    ) {
      return (err as { message: string }).message;
    }
    return fallback;
  },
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
    children: React.ReactNode;
  }) => {
    const searchStr = search
      ? "?" +
        new URLSearchParams(
          search as Record<string, string>,
        ).toString()
      : "";
    return (
      <a href={`${to}${searchStr}`} {...props}>
        {children}
      </a>
    );
  },
  useNavigate: () => routerMocks.navigate,
}));

import { releaseTenantHold } from "@/lib/bootCache";
import { forgetInvitationAttempts } from "@/lib/invitation";

import { AcceptInvitation } from "./accept-invitation";

function renderWithQuery(ui: React.ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("AcceptInvitation", () => {
  beforeEach(async () => {
    forgetInvitationAttempts();
    vi.clearAllMocks();
    routerMocks.search.current = {};
    // An accept switches organization, which holds every query until the gate (not rendered) releases it.
    await releaseTenantHold(new QueryClient(), false);
  });

  it("missing id: shows error and no actions", () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });
    routerMocks.search.current = {};

    renderWithQuery(<AcceptInvitation />);

    expect(
      screen.getByText("This invitation link is missing an id."),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Create account" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Accept invitation" }),
    ).not.toBeInTheDocument();
  });

  it("signed out: offers Sign in and Create account carrying the invitation id and never calls accept", () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: null,
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };

    renderWithQuery(<AcceptInvitation />);

    expect(
      screen.getByText(/You have been invited to an organization on APRON/i),
    ).toBeInTheDocument();
    expect(screen.queryByText("Unauthorized")).not.toBeInTheDocument();

    const signInLink = screen.getByRole("link", { name: "Sign in" });
    expect(signInLink).toHaveAttribute("href", "/sign-in?invitation=inv-1");

    const createAccountLink = screen.getByRole("link", {
      name: "Create account",
    });
    expect(createAccountLink).toHaveAttribute(
      "href",
      "/sign-up?invitation=inv-1",
    );

    expect(
      mockedAuthClient.organization.acceptInvitation,
    ).not.toHaveBeenCalled();
    expect(mockedAuthClient.organization.getInvitation).not.toHaveBeenCalled();
  });

  it("signed in: names the organization and inviter and accepts on click", async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "invitee@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };
    mockedAuthClient.organization.getInvitation.mockResolvedValueOnce({
      data: {
        organizationName: "Harbor Fresh Foods",
        inviterEmail: "admin@harborfresh.test",
        role: "member",
        organizationId: "org-1",
      },
      error: null,
    });
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: { invitation: { organizationId: "org-1" } },
      error: null,
    });
    mockedAuthClient.organization.setActive.mockResolvedValueOnce({});

    renderWithQuery(<AcceptInvitation />);

    await waitFor(() => {
      expect(
        screen.getByText(/admin@harborfresh\.test invited you to join Harbor Fresh Foods as buyer/i),
      ).toBeInTheDocument();
    });

    const acceptBtn = screen.getByRole("button", { name: "Accept invitation" });
    fireEvent.click(acceptBtn);

    await waitFor(() => {
      expect(
        mockedAuthClient.organization.acceptInvitation,
      ).toHaveBeenCalledWith({ invitationId: "inv-1" });
      expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({
        organizationId: "org-1",
      });
      expect(routerMocks.navigate).toHaveBeenCalledWith({ to: "/" });
    });
  });

  it("accept=true accepts once automatically and goes home", async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "invitee@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1", accept: true };
    mockedAuthClient.organization.getInvitation.mockResolvedValue({
      data: {
        organizationName: "Harbor Fresh Foods",
        inviterEmail: "admin@harborfresh.test",
        role: "member",
        organizationId: "org-1",
      },
      error: null,
    });
    mockedAuthClient.organization.acceptInvitation.mockResolvedValue({
      data: { invitation: { organizationId: "org-1" } },
      error: null,
    });
    mockedAuthClient.organization.setActive.mockResolvedValue({});

    renderWithQuery(
      <StrictMode>
        <AcceptInvitation />
      </StrictMode>,
    );

    await waitFor(() => {
      expect(routerMocks.navigate).toHaveBeenCalledWith({ to: "/" });
    });
    expect(mockedAuthClient.organization.acceptInvitation).toHaveBeenCalledTimes(1);
    expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({
      organizationId: "org-1",
    });
  });

  it("not the recipient: explains and offers Sign out", async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "wrong@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };
    mockedAuthClient.organization.getInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "YOU_ARE_NOT_THE_RECIPIENT_OF_THE_INVITATION",
        message: "You are not the recipient",
      },
    });

    renderWithQuery(<AcceptInvitation />);

    await waitFor(() => {
      expect(
        screen.getByText("This invitation is for a different email address."),
      ).toBeInTheDocument();
    });

    const signOutBtn = screen.getByRole("button", { name: "Sign out" });
    fireEvent.click(signOutBtn);
    expect(mockedAuthClient.signOut).toHaveBeenCalled();
  });

  it("invalid or expired invitation: explains", async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "invitee@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };
    mockedAuthClient.organization.getInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "INVITATION_NOT_FOUND",
        message: "Invitation not found",
      },
    });

    renderWithQuery(<AcceptInvitation />);

    await waitFor(() => {
      expect(
        screen.getByText("This invitation is no longer valid."),
      ).toBeInTheDocument();
    });
  });

  it('shows "This invitation link is not valid." when the auth service rejects the id', async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "invitee@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };
    mockedAuthClient.organization.getInvitation.mockResolvedValueOnce({
      data: {
        organizationName: "Harbor Fresh Foods",
        inviterEmail: "admin@harborfresh.test",
        role: "member",
        organizationId: "org-1",
      },
      error: null,
    });
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "INVALID_ID",
        message: "invitationId is not a valid id.",
        status: 400,
      },
    });

    renderWithQuery(<AcceptInvitation />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept invitation" }),
    );

    expect(
      await screen.findByText("This invitation link is not valid."),
    ).toBeInTheDocument();
    expect(mockedAuthClient.organization.setActive).not.toHaveBeenCalled();
  });

  it("shows server error message when the error is not INVALID_ID", async () => {
    mockedAuthClient.useSession.mockReturnValue({
      data: { user: { email: "invitee@harborfresh.test" } },
      isPending: false,
    });
    routerMocks.search.current = { id: "inv-1" };
    mockedAuthClient.organization.getInvitation.mockResolvedValueOnce({
      data: {
        organizationName: "Harbor Fresh Foods",
        inviterEmail: "admin@harborfresh.test",
        role: "member",
        organizationId: "org-1",
      },
      error: null,
    });
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "INVITATION_NOT_FOUND",
        message: "Invitation not found",
        status: 400,
      },
    });

    renderWithQuery(<AcceptInvitation />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Accept invitation" }),
    );

    expect(await screen.findByText("Invitation not found")).toBeInTheDocument();
    expect(mockedAuthClient.organization.setActive).not.toHaveBeenCalled();
  });
});
