import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type { Settings } from "@/lib/settings";

const mocks = vi.hoisted(() => ({
  GET: vi.fn(),
  PUT: vi.fn(),
  role: "admin",
  inviteMember: vi.fn(),
}));

vi.mock("@/lib/apiClient", () => ({ apiClient: { GET: mocks.GET, PUT: mocks.PUT } }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role?: string) => role === "admin",
  authClient: {
    useActiveOrganization: () => ({
      data: {
        id: "org-1",
        name: "Harbor Fresh Foods Ltd",
        members: [
          { id: "m-1", role: "owner", userId: "u-1", user: { name: "Lena Fischer", email: "lena@harborfresh.example" } },
          { id: "m-2", role: "admin", userId: "u-2", user: { name: "Harbor Admin", email: "admin@harborfresh.example" } },
          { id: "m-3", role: "member", userId: "u-3", user: { name: "Harbor Buyer", email: "buyer@harborfresh.example" } },
        ],
        invitations: [],
      },
    }),
    useSession: () => ({ data: { user: { id: "u-1" } } }),
    organization: { inviteMember: mocks.inviteMember },
  },
}));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => options,
  Link: ({ to, hash, children, className }: { to: string; hash?: string; children: ReactNode; className?: string }) => (
    <a href={hash === undefined ? to : `${to}#${hash}`} className={className}>
      {children}
    </a>
  ),
}));

import { Setup } from "./setup";

function settingsFixture(overrides: Partial<Settings> = {}): Settings {
  return {
    id: "11111111-1111-1111-1111-111111111111",
    tenant_id: "22222222-2222-2222-2222-222222222222",
    base_currency: "USD",
    region: "us",
    timezone: "UTC",
    region_locked: true,
    region_locked_at: "2026-10-01T00:00:00Z",
    retention_days: 365,
    tax_default: "unknown",
    digest_enabled: true,
    autonomy_level: 1,
    won_definition: "Supplier-written confirmation",
    single_site: true,
    compare_across_sites: false,
    checklist: {
      nda_dpa_signed: "done",
      region_retention_decided: "done",
      mailbox_connected: "done",
      policy_limits_set: "done",
    },
    score_weights: {},
    created_at: "2026-10-01T00:00:00Z",
    updated_at: "2026-10-12T10:02:00Z",
    ...overrides,
  };
}

function renderSetup(client = new QueryClient({ defaultOptions: { queries: { retry: false } } })) {
  render(
    <QueryClientProvider client={client}>
      <Setup />
    </QueryClientProvider>,
  );
  return client;
}

describe("setup", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.PUT.mockReset();
    mocks.inviteMember.mockReset();
    mocks.role = "admin";
  });

  it("holds the page's shape while settings load", () => {
    mocks.GET.mockReturnValue(new Promise(() => {}));
    renderSetup();
    expect(screen.getByRole("status", { name: "Loading setup" })).toBeInTheDocument();
  });

  it("is one page with a side index, the last save, and each section", async () => {
    mocks.GET.mockResolvedValue({ data: settingsFixture() });
    renderSetup();

    expect(await screen.findByText("Locked: documents exist")).toBeInTheDocument();
    const index = screen.getByRole("navigation", { name: "Setup sections" });
    expect(index).toHaveTextContent("People3");
    expect(index).toHaveTextContent("Onboarding4 of 10");
    expect(screen.getByRole("link", { name: "Supplier email" })).toHaveAttribute("href", "/setup/email");
    expect(screen.getByRole("link", { name: /People/ })).toHaveAttribute("href", "/setup#people");
    expect(screen.getByText(/^Saved Oct 12, 10:02$/)).toBeInTheDocument();

    expect(screen.getByRole("heading", { name: "People" }).parentElement).toHaveTextContent(
      "Admin: approves high risk, edits policy. Buyer: reviews, drafts, approves medium risk.",
    );
    expect(screen.getByText("4 of 10 done · none of these block work")).toBeInTheDocument();
    expect(screen.getByText("Level 1, Draft")).toBeInTheDocument();
  });

  it("on the first day the region is still a choice and nothing is checked off", async () => {
    mocks.GET.mockResolvedValue({ data: settingsFixture({ region_locked: false, checklist: {} }) });
    renderSetup();

    expect(await screen.findByRole("button", { name: "EU" })).toBeEnabled();
    expect(screen.getByText("0 of 10 done · none of these block work")).toBeInTheDocument();
  });

  it("tells a buyer settings are admin only and where the forwarding address is", async () => {
    mocks.role = "buyer";
    mocks.GET.mockRejectedValue(new ApiError(403, "forbidden", "Forbidden", undefined, undefined, undefined));
    renderSetup();

    expect(await screen.findByText("Admin only")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Workspace settings, people and the onboarding checklist are managed by an admin. Ask one to change them.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByLabelText("Base currency")).toBeNull();
    expect(screen.getByRole("link", { name: "Supplier email" })).toHaveAttribute("href", "/setup/email");
  });

  it("keeps the loaded settings when a refresh fails and says when they loaded", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["settings"], settingsFixture(), { updatedAt: Date.UTC(2026, 0, 12, 10, 2) });
    mocks.GET.mockRejectedValue(new TypeError("Failed to fetch"));
    renderSetup(client);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Couldn't refresh the settings: no answer from the server. Showing what loaded at 10:02.",
    );
    expect(screen.getByLabelText("Base currency")).toHaveValue("USD");

    mocks.GET.mockResolvedValue({ data: settingsFixture() });
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => {
      expect(screen.queryByText(/Couldn't refresh/)).toBeNull();
    });
  });

  it("says an invitee is already a member under the invite field", async () => {
    mocks.GET.mockResolvedValue({ data: settingsFixture() });
    mocks.inviteMember.mockResolvedValue({
      data: null,
      error: { code: "USER_IS_ALREADY_A_MEMBER_OF_THIS_ORGANIZATION", message: "User is already a member of this organization" },
    });
    renderSetup();

    fireEvent.change(await screen.findByLabelText("Email"), { target: { value: "buyer@harborfresh.example" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("This person is already a member.");
  });
});
