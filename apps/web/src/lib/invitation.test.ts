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
  fetchInvitationPreview,
  forgetInvitationAttempts,
  invitationCallbackURL,
  invitedAs,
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

describe("fetchInvitationPreview", () => {
  const preview = { organizationName: "Harbor Fresh Foods", inviterEmail: "admin@harborfresh.test", role: "member" };

  function answer(status: number, body: unknown) {
    return vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response(JSON.stringify(body), { status }));
  }

  it("reads the public preview for the id", async () => {
    const fetchSpy = answer(200, preview);
    expect(await fetchInvitationPreview("inv 1")).toEqual(preview);
    expect(fetchSpy).toHaveBeenCalledWith("/api/auth/invitation-preview?id=inv%201");
  });

  it("is null when the invitation is unknown, used, expired or malformed", async () => {
    answer(404, { code: "INVITATION_NOT_FOUND" });
    expect(await fetchInvitationPreview("inv-1")).toBeNull();
    answer(400, { code: "INVALID_ID" });
    expect(await fetchInvitationPreview("x")).toBeNull();
  });

  it("throws when the service fails or answers something else", async () => {
    answer(502, {});
    await expect(fetchInvitationPreview("inv-1")).rejects.toThrow();
    answer(200, { organizationName: "Harbor" });
    await expect(fetchInvitationPreview("inv-1")).rejects.toThrow();
  });
});

describe("invitedAs", () => {
  it("names the role in words with what it may do", () => {
    expect(invitedAs("member")).toEqual({ role: "a buyer", may: "Buyers review, draft and approve medium-risk asks." });
    expect(invitedAs("admin").role).toBe("an admin");
    expect(invitedAs("owner").role).toBe("an admin");
  });
});
