import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import { ApiError } from "@/api/client";
import type { components } from "@/api/types";

type MockState = {
  GET: Mock;
  POST: Mock;
  PATCH: Mock;
  DELETE: Mock;
  role: "admin" | "buyer" | undefined;
};

const mocks: MockState = vi.hoisted(() => ({
  GET: vi.fn(),
  POST: vi.fn(),
  PATCH: vi.fn(),
  DELETE: vi.fn(),
  role: "admin",
}));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role?: string) => role === "admin",
  authClient: { useActiveOrganization: () => ({ data: { members: [{}, {}, {}] } }) },
}));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    ...options,
  }),
  useNavigate: () => vi.fn(),
  Link: ({ to, hash, children, className }: { to: string; hash?: string; children: ReactNode; className?: string }) => (
    <a href={hash === undefined ? to : `${to}#${hash}`} className={className}>
      {children}
    </a>
  ),
}));

import { CopyField } from "./CopyField";
import { SetupEmail } from "@/routes/setup_.email";
import { Mailboxes } from "@/routes/setup_.mailboxes";

type Mailbox = components["schemas"]["MailboxOut"];
type IngestStats = components["schemas"]["IngestStatsResponse"];

const ADDRESS = "in+harbor_key@ingest.example.com";
const SYNC_OFF = new ApiError(404, "feature_disabled", "Mailbox sync is not enabled", undefined, undefined, undefined);

function mailboxFixture(overrides: Partial<Mailbox> = {}): Mailbox {
  return {
    id: "mb-11111111-1111-7111-8111-111111111111",
    tenant_id: "22222222-2222-7222-8222-222222222222",
    provider: "google",
    email_address: "procurement@harborfresh.com",
    folder_id: "folder-1",
    folder_name: "Supplier Quotes",
    status: "connected",
    last_synced_at: "2026-09-15T12:00:00Z",
    last_error: null,
    created_at: "2026-09-14T00:00:00Z",
    updated_at: "2026-09-15T12:00:00Z",
    ...overrides,
  };
}

/** GET /mailboxes: the rows and whether this deployment syncs mailboxes (#797). */
const list = (items: Mailbox[], syncEnabled = true) => ({ data: { sync_enabled: syncEnabled, items } });

function statsFixture(overrides: Partial<IngestStats> = {}): IngestStats {
  return {
    manual_forward_count_this_month: 14,
    email_count_this_month: 14,
    gmail_count_this_month: 0,
    total_count_this_month: 14,
    by_source: { email: 14 },
    ...overrides,
  };
}

/** Answers each GET path from `answers`; a function answer may reject. Settings answer only for an admin. */
function serve(answers: Partial<Record<string, () => Promise<unknown>>>): void {
  mocks.GET.mockImplementation((path: string) => {
    const answer = answers[path];
    if (answer) return answer();
    if (path === "/ingest/address") return Promise.resolve({ data: { ingest_address: ADDRESS } });
    if (path === "/ingest/stats") return Promise.resolve({ data: statsFixture() });
    if (path === "/mailboxes") return Promise.resolve(list([mailboxFixture()]));
    if (path === "/settings") return Promise.resolve({ data: { checklist: { nda_dpa_signed: "done" }, timezone: "UTC" } });
    if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
    throw new Error(`Unexpected GET ${path}`);
  });
}

function renderWithQuery(ui: ReactElement, client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })) {
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>);
}

const row = (name: RegExp): HTMLElement => screen.getByRole("row", { name });

describe("supplier email", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.PATCH.mockReset();
    mocks.DELETE.mockReset();
    mocks.role = "admin";
  });

  it("holds the page's shape while it loads", () => {
    mocks.GET.mockReturnValue(new Promise(() => {}));
    renderWithQuery(<SetupEmail />);
    expect(screen.getByRole("status", { name: "Loading email setup" })).toBeInTheDocument();
  });

  it("reads the address the documents screen already cached under the same key", async () => {
    serve({});
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    client.setQueryData(["ingest-address"], { ingest_address: ADDRESS });
    renderWithQuery(<SetupEmail />, client);

    expect(await screen.findByTestId("ingest-address")).toHaveTextContent(ADDRESS);
  });

  it("puts the forwarding address first, then each way mail arrives, in order", async () => {
    serve({});
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByTestId("ingest-address")).toHaveTextContent(ADDRESS);
    expect(screen.getByText("always works, whatever else is set up")).toBeInTheDocument();
    await screen.findByText("Connected Google mailbox");

    const rows = screen.getAllByRole<HTMLTableRowElement>("row").slice(1);
    expect(rows.map((r) => r.cells[1]?.textContent)).toEqual([
      "Connected Google mailbox",
      "IT allow-list",
      "You forward it",
      "Shared mailbox",
    ]);
    // In the tenant's timezone (UTC here) once /settings/display answers.
    await waitFor(() => {
      expect(row(/Connected Google mailbox/)).toHaveTextContent(
        /Connected.*procurement@harborfresh\.com · Supplier Quotes · synced Sep 15, 12:00/,
      );
    });
    expect(row(/Connected Google mailbox/)).toContainElement(screen.getByRole("link", { name: "Choose folder" }));
    expect(row(/IT allow-list/)).toHaveTextContent("Not set up");
    expect(row(/You forward it/)).toHaveTextContent("In use14 emails this month");
    expect(row(/Shared mailbox/)).toHaveTextContent("Not set up");
    expect(screen.getByRole("navigation", { name: "Setup sections" })).toHaveTextContent("Onboarding1 of 10");
  });

  it("on the first day offers Connect while forwarding works", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([])) });
    renderWithQuery(<SetupEmail />);

    const google = await screen.findByRole("row", { name: /Google mailbox/ });
    expect(google).toHaveTextContent("Not connected");
    expect(google).toHaveTextContent("forwarding works meanwhile");
    expect(screen.getByRole("button", { name: "Connect" })).toBeInTheDocument();
  });

  it("a broken mailbox says why and offers Reconnect", async () => {
    serve({
      "/mailboxes": () =>
        Promise.resolve(list([mailboxFixture({ status: "error", last_error: "Google access was revoked" })])),
    });
    renderWithQuery(<SetupEmail />);

    const google = await screen.findByRole("row", { name: /Google mailbox/ });
    expect(google).toHaveTextContent("Sync failed");
    expect(google).toHaveTextContent("Google access was revoked");
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
  });

  it("says up front when mailbox sync is off here and that forwarding still works", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([], false)) });
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText("Mailbox sync is off in this deployment. Forwarding still works.")).toBeInTheDocument();
    expect(row(/Google mailbox/)).toHaveTextContent("Off here");
    expect(screen.queryByRole("button", { name: "Connect" })).toBeNull();
  });

  it("an older API that refuses the list when sync is off reads the same", async () => {
    serve({ "/mailboxes": () => Promise.reject(SYNC_OFF) });
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText("Mailbox sync is off in this deployment. Forwarding still works.")).toBeInTheDocument();
  });

  it("a connect refused because sync is off shows the same note", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([])) });
    mocks.POST.mockRejectedValue(SYNC_OFF);
    renderWithQuery(<SetupEmail />);

    fireEvent.click(await screen.findByRole("button", { name: "Connect" }));
    expect(await screen.findByText("Mailbox sync is off in this deployment. Forwarding still works.")).toBeInTheDocument();
  });

  it("a forwarding address that failed to load can be tried again", async () => {
    serve({ "/ingest/address": () => Promise.reject(new TypeError("Failed to fetch")) });
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText("could not be loaded.")).toBeInTheDocument();
    serve({});
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(ADDRESS)).toBeInTheDocument();
  });

  it("a buyer sees the address and no connect, and never asks for settings", async () => {
    mocks.role = "buyer";
    serve({ "/mailboxes": () => Promise.resolve(list([])) });
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText(ADDRESS)).toBeInTheDocument();
    await screen.findByRole("row", { name: /Google mailbox/ });
    expect(screen.queryByRole("button", { name: /connect/i })).toBeNull();
    expect(mocks.GET).not.toHaveBeenCalledWith("/settings", expect.anything());
  });

  it("no copy button without an address", async () => {
    serve({ "/ingest/address": () => Promise.resolve({ data: { ingest_address: null } }) });
    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText(/none assigned/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /copy/i })).toBeNull();
  });
});

describe("mailboxes", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.PATCH.mockReset();
    mocks.DELETE.mockReset();
    mocks.role = "admin";
  });

  it("holds the table's shape while mailboxes load", () => {
    mocks.GET.mockReturnValue(new Promise(() => {}));
    renderWithQuery(<Mailboxes />);
    expect(screen.getByRole("status", { name: "Loading mailboxes" })).toBeInTheDocument();
  });

  it("lists each mailbox with the folder APRON reads, its status and last sync", async () => {
    serve({});
    renderWithQuery(<Mailboxes />);

    const mailbox = await screen.findByRole("row", { name: /procurement@harborfresh\.com/ });
    expect(mailbox).toHaveTextContent("Supplier Quotes");
    expect(mailbox).toHaveTextContent("Connected");
    await waitFor(() => {
      expect(mailbox).toHaveTextContent("Sep 15, 12:00");
    });
    expect(screen.getByRole("button", { name: "Disconnect" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Connect a Google mailbox" })).toBeInTheDocument();
  });

  it("the folder picker opens in place, says only one folder is read, and saves the pick", async () => {
    serve({
      "/mailboxes/{mailbox_id}/folders": () =>
        Promise.resolve({
          data: [
            { id: "inbox", name: "Inbox" },
            { id: "folder-1", name: "Supplier Quotes" },
          ],
        }),
    });
    mocks.PATCH.mockResolvedValue({ data: mailboxFixture({ folder_id: "inbox", folder_name: "Inbox" }) });
    renderWithQuery(<Mailboxes />);

    const folder = await screen.findByRole("button", { name: /Supplier Quotes/ });
    expect(folder).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(folder);
    expect(folder).toHaveAttribute("aria-expanded", "true");

    const picker = await screen.findByRole("group", { name: "Pick the folder APRON reads" });
    expect(picker).toHaveTextContent("only this one");
    expect(await screen.findByRole("button", { name: /Supplier Quotes.*chosen/ })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Inbox" }));
    await waitFor(() => {
      expect(mocks.PATCH).toHaveBeenCalledWith("/mailboxes/{mailbox_id}", {
        params: { path: { mailbox_id: mailboxFixture().id } },
        body: { folder_id: "inbox", folder_name: "Inbox" },
      });
    });
  });

  it("a mailbox without folders says how to make one", async () => {
    serve({ "/mailboxes/{mailbox_id}/folders": () => Promise.resolve({ data: [] }) });
    renderWithQuery(<Mailboxes />);

    fireEvent.click(await screen.findByRole("button", { name: /Supplier Quotes/ }));
    expect(await screen.findByText("No folders in this mailbox.")).toBeInTheDocument();
    expect(screen.getByText("Create a folder for supplier mail in Gmail, then open this list again.")).toBeInTheDocument();
  });

  it("on the first day offers Connect and the forwarding address", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([])) });
    renderWithQuery(<Mailboxes />);

    expect(await screen.findByText("No mailbox connected yet.")).toBeInTheDocument();
    expect(await screen.findByText(new RegExp(`Until then, forward them to ${ADDRESS.replace(/[.+]/g, "\\$&")}\\.`))).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Connect a Google mailbox" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Copy address" })).toBeInTheDocument();
  });

  it("says up front when sync is off here, with no Connect, and keeps a mailbox listed", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([], false)) });
    const { unmount } = renderWithQuery(<Mailboxes />);
    expect(await screen.findByText("Mailbox sync is off in this deployment.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Connect a Google mailbox" })).toBeNull();
    unmount();

    serve({ "/mailboxes": () => Promise.resolve(list([mailboxFixture()], false)) });
    renderWithQuery(<Mailboxes />);
    expect(await screen.findByText("Mailbox sync is off in this deployment. Forwarding still works.")).toBeInTheDocument();
    expect(screen.getByText("procurement@harborfresh.com")).toBeInTheDocument();
  });

  it("a connect refused because sync is off says forwarding still works", async () => {
    serve({ "/mailboxes": () => Promise.resolve(list([])) });
    mocks.POST.mockRejectedValue(SYNC_OFF);
    renderWithQuery(<Mailboxes />);

    fireEvent.click(await screen.findByRole("button", { name: "Connect a Google mailbox" }));
    expect(await screen.findByText("Mailbox sync is off in this deployment.")).toBeInTheDocument();
    expect(
      screen.getByText("Supplier mail still reaches APRON when you forward it to your workspace address."),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy address" })).toBeInTheDocument();
  });

  it("a broken mailbox says why and offers Reconnect", async () => {
    serve({
      "/mailboxes": () => Promise.resolve(list([mailboxFixture({ status: "error", last_error: "Google access expired" })])),
    });
    renderWithQuery(<Mailboxes />);

    const mailbox = await screen.findByRole("row", { name: /procurement@harborfresh\.com/ });
    expect(mailbox).toHaveTextContent("Error");
    expect(mailbox).toHaveTextContent("Google access expired");
    expect(screen.getByRole("button", { name: "Reconnect" })).toBeInTheDocument();
  });

  it("a buyer reads the mailboxes and changes nothing", async () => {
    mocks.role = "buyer";
    serve({});
    renderWithQuery(<Mailboxes />);

    expect(await screen.findByText("procurement@harborfresh.com")).toBeInTheDocument();
    expect(screen.getByText("Only an admin can connect a mailbox or change its folder.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /connect|disconnect|supplier quotes/i })).toBeNull();
  });

  it("keeps the mailboxes when a refresh fails and says when they loaded", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["mailboxes"], { sync_enabled: true, items: [mailboxFixture()] }, { updatedAt: Date.UTC(2026, 0, 12, 10, 2) });
    serve({ "/mailboxes": () => Promise.reject(new TypeError("Failed to fetch")) });
    renderWithQuery(<Mailboxes />, client);

    expect(await screen.findByText(/Couldn't refresh mailboxes: no answer from the server\. Showing what loaded at 10:02\./)).toBeInTheDocument();
    expect(screen.getByText("procurement@harborfresh.com")).toBeInTheDocument();
  });
});

describe("copy field", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("falls back when the clipboard is unavailable", async () => {
    // Subcase 1: navigator.clipboard.writeText present and resolving
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    vi.useFakeTimers();

    const view1 = render(<CopyField label="Forwarding address" value="in+test@ingest.example.com" testId="ingest-address" />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /copy/i }));
      await Promise.resolve();
    });

    expect(writeText).toHaveBeenCalledWith("in+test@ingest.example.com");
    expect(screen.getByText("Copied")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.queryByText("Copied")).toBeNull();
    view1.unmount();
    vi.useRealTimers();

    // Subcase 2: navigator.clipboard is undefined / unavailable
    Object.defineProperty(navigator, "clipboard", { value: undefined, configurable: true });
    const execSpy = vi.fn().mockReturnValue(true);
    // eslint-disable-next-line @typescript-eslint/no-deprecated
    document.execCommand = execSpy;

    render(<CopyField label="Forwarding address" value="in+test@ingest.example.com" testId="ingest-address" />);
    fireEvent.click(screen.getByRole("button", { name: /copy/i }));

    expect(execSpy).toHaveBeenCalledWith("copy");
    expect(screen.getByText("Copied")).toBeInTheDocument();
  });
});
