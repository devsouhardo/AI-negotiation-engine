import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => {
  const acceptInvitation = vi.fn();
  const setActive = vi.fn();
  const navigate = vi.fn();
  const search: { id?: string } = { id: "accept-invitation" };
  return {
    acceptInvitation,
    setActive,
    navigate,
    search,
    authClient: {
      organization: {
        acceptInvitation,
        setActive,
      },
    },
  };
});

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (opts: object) => ({
    ...opts,
    useSearch: () => mocks.search,
  }),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
  useNavigate: () => mocks.navigate,
}));

vi.mock("@/lib/auth", () => ({
  authClient: mocks.authClient,
  authErrorMessage: (error: unknown, fallback: string): string => {
    if (
      typeof error === "object" &&
      error !== null &&
      "message" in error &&
      typeof (error as { message?: unknown }).message === "string" &&
      (error as { message: string }).message.trim() !== ""
    ) {
      return (error as { message: string }).message;
    }
    return fallback;
  },
}));

import { AcceptInvitation } from "./accept-invitation";

describe("accept-invitation route", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.search.id = "accept-invitation";
  });

  it('shows "This invitation link is not valid." when the auth service rejects the id', async () => {
    mocks.acceptInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "INVALID_ID",
        message: "invitationId is not a valid id.",
        status: 400,
      },
    });

    render(<AcceptInvitation />);
    fireEvent.click(screen.getByRole("button", { name: "Accept invitation" }));

    expect(
      await screen.findByText("This invitation link is not valid."),
    ).toBeInTheDocument();
    expect(mocks.setActive).not.toHaveBeenCalled();
  });

  it("shows server error message when the error is not INVALID_ID", async () => {
    mocks.acceptInvitation.mockResolvedValueOnce({
      data: null,
      error: {
        code: "INVITATION_NOT_FOUND",
        message: "Invitation not found",
        status: 400,
      },
    });

    render(<AcceptInvitation />);
    fireEvent.click(screen.getByRole("button", { name: "Accept invitation" }));

    expect(await screen.findByText("Invitation not found")).toBeInTheDocument();
    expect(mocks.setActive).not.toHaveBeenCalled();
  });
});
