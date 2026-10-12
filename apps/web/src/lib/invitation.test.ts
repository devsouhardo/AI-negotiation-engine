import { beforeEach, describe, expect, it, vi } from "vitest";

const mockedAuthClient = vi.hoisted(() => ({
  organization: {
    acceptInvitation: vi.fn(),
    setActive: vi.fn(),
  },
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
import {
  acceptAndActivate,
  forgetInvitationAttempts,
  invitationCallbackURL,
  validateInvitationSearch,
} from "./invitation";

describe("invitationCallbackURL", () => {
  it("encodes invitation id into callbackURL", () => {
    expect(invitationCallbackURL("inv 123")).toBe(
      "/accept-invitation?id=inv%20123&accept=true",
    );
  });
});

describe("validateInvitationSearch", () => {
  it("keeps string invitation search param", () => {
    expect(validateInvitationSearch({ invitation: "inv-1" })).toEqual({
      invitation: "inv-1",
    });
  });

  it("drops non-string invitation search param", () => {
    expect(validateInvitationSearch({ invitation: 123 })).toEqual({});
    expect(validateInvitationSearch({})).toEqual({});
  });
});

describe("acceptAndActivate", () => {
  beforeEach(() => {
    forgetInvitationAttempts();
    vi.clearAllMocks();
  });

  it("accepts and sets active organization on success", async () => {
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: { invitation: { organizationId: "org-1" } },
      error: null,
    });
    mockedAuthClient.organization.setActive.mockResolvedValueOnce({});

    const err = await acceptAndActivate("inv-1");

    expect(err).toBeNull();
    expect(mockedAuthClient.organization.acceptInvitation).toHaveBeenCalledWith({
      invitationId: "inv-1",
    });
    expect(mockedAuthClient.organization.setActive).toHaveBeenCalledWith({
      organizationId: "org-1",
    });
  });

  it("returns error message when acceptInvitation returns an error", async () => {
    mockedAuthClient.organization.acceptInvitation.mockResolvedValueOnce({
      data: null,
      error: { message: "Invitation expired" },
    });

    const err = await acceptAndActivate("inv-1");

    expect(err).toBe("Invitation expired");
    expect(mockedAuthClient.organization.setActive).not.toHaveBeenCalled();
  });

  it("returns fallback message when acceptInvitation rejects", async () => {
    mockedAuthClient.organization.acceptInvitation.mockRejectedValueOnce(
      new Error("Network failure"),
    );

    const err = await acceptAndActivate("inv-1");

    expect(err).toBe("Network failure");
  });

  it("shares one attempt when the accept page remounts mid-accept", async () => {
    mockedAuthClient.organization.acceptInvitation.mockResolvedValue({
      data: { invitation: { organizationId: "org-1" } },
      error: null,
    });
    mockedAuthClient.organization.setActive.mockResolvedValue({ data: {}, error: null });

    expect(await Promise.all([acceptAndActivate("inv-1"), acceptAndActivate("inv-1")])).toEqual([null, null]);
    expect(await acceptAndActivate("inv-1")).toBeNull();

    expect(mockedAuthClient.organization.acceptInvitation).toHaveBeenCalledTimes(1);
  });
});
