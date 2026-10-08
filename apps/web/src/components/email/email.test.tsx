import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, fireEvent } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import { ApiError } from "@/api/client";
import type { components } from "@/api/types";

type MockState = {
  GET: Mock;
  POST: Mock;
  DELETE: Mock;
  role: "admin" | "buyer" | undefined;
};

const mocks: MockState = vi.hoisted(() => ({
  GET: vi.fn(),
  POST: vi.fn(),
  DELETE: vi.fn(),
  role: "admin",
}));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/auth", () => ({
  useRole: () => mocks.role,
  isAdmin: (role?: string) => role === "admin",
}));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    ...options,
  }),
  useNavigate: () => vi.fn(),
  Link: ({ to, children }: { to: string; children: ReactNode }) => <a href={to}>{children}</a>,
}));

import { CopyField } from "./CopyField";
import { SetupEmail } from "@/routes/setup_.email";
import { Mailboxes } from "@/routes/setup_.mailboxes";

type Mailbox = components["schemas"]["MailboxOut"];
type IngestAddress = components["schemas"]["IngestAddressResponse"];
type IngestStats = components["schemas"]["IngestStatsResponse"];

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

function addressFixture(): IngestAddress {
  return { ingest_address: "in+harbor_key@ingest.example.com" };
}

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

function renderWithQuery(ui: ReactElement) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>{ui}</QueryClientProvider>,
  );
}

describe("email setup screen", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.DELETE.mockReset();
    mocks.role = "admin";
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders four tiers with statuses", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") {
        return Promise.resolve({ data: [mailboxFixture()] });
      }
      if (path === "/ingest/address") {
        return Promise.resolve({ data: addressFixture() });
      }
      if (path === "/ingest/stats") {
        return Promise.resolve({ data: statsFixture() });
      }
      throw new Error(`Unexpected GET ${path}`);
    });

    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText("Google mailbox connector")).toBeInTheDocument();
    expect(screen.getByText("IT allow-list")).toBeInTheDocument();
    expect(screen.getByText("Manual forward")).toBeInTheDocument();
    expect(screen.getByText("Shared mailbox")).toBeInTheDocument();

    expect(screen.getByText(/connected: procurement@harborfresh\.com/i)).toBeInTheDocument();
    expect(screen.getAllByText("not configured").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("used 14 times this month")).toBeInTheDocument();
  });

  it("gmail 404 feature_disabled shows pending notice", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") {
        return Promise.reject(
          new ApiError(404, "feature_disabled", "Mailbox sync is not enabled", undefined, undefined, undefined),
        );
      }
      if (path === "/ingest/address") {
        return Promise.resolve({ data: addressFixture() });
      }
      if (path === "/ingest/stats") {
        return Promise.resolve({ data: statsFixture({ manual_forward_count_this_month: 0 }) });
      }
      throw new Error(`Unexpected GET ${path}`);
    });

    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText(/Gmail/i)).toBeInTheDocument();
    expect(screen.getByText("pending")).toBeInTheDocument();
    expect(screen.queryByText(/could not be loaded/i)).toBeNull();
  });

  it("connect controls admin only", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") return Promise.resolve({ data: [] });
      if (path === "/ingest/address") return Promise.resolve({ data: addressFixture() });
      if (path === "/ingest/stats") return Promise.resolve({ data: statsFixture() });
      throw new Error(`Unexpected GET ${path}`);
    });

    mocks.role = "buyer";
    const buyerView = renderWithQuery(<SetupEmail />);
    await screen.findByText("Google mailbox connector");
    expect(screen.queryByRole("button", { name: /connect/i })).toBeNull();
    expect(mocks.GET).not.toHaveBeenCalledWith("/settings", expect.anything());
    buyerView.unmount();

    mocks.GET.mockClear();
    mocks.role = "admin";
    renderWithQuery(<SetupEmail />);
    await screen.findByText("Google mailbox connector");
    expect(screen.getByRole("button", { name: /connect/i })).toBeInTheDocument();
  });

  it("buyer sees the forwarding address", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") return Promise.resolve({ data: [] });
      if (path === "/ingest/address") return Promise.resolve({ data: addressFixture() });
      if (path === "/ingest/stats") return Promise.resolve({ data: statsFixture() });
      throw new Error(`Unexpected GET ${path}`);
    });
    mocks.role = "buyer";

    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText("in+harbor_key@ingest.example.com")).toBeInTheDocument();
    expect(screen.queryByText(/not available/i)).toBeNull();
  });

  it("no copy button without an address", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") return Promise.resolve({ data: [] });
      if (path === "/ingest/address") return Promise.resolve({ data: { ingest_address: null } });
      if (path === "/ingest/stats") return Promise.resolve({ data: statsFixture() });
      throw new Error(`Unexpected GET ${path}`);
    });
    mocks.role = "buyer";

    renderWithQuery(<SetupEmail />);

    expect(await screen.findByText(/none assigned/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /copy/i })).toBeNull();
  });

  it("admin connect failure is shown", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") return Promise.resolve({ data: [] });
      if (path === "/ingest/address") return Promise.resolve({ data: addressFixture() });
      if (path === "/ingest/stats") return Promise.resolve({ data: statsFixture() });
      throw new Error(`Unexpected GET ${path}`);
    });
    mocks.POST.mockRejectedValue(
      new ApiError(404, "feature_disabled", "Mailbox sync is not enabled", undefined, undefined, undefined),
    );

    renderWithQuery(<SetupEmail />);
    fireEvent.click(await screen.findByRole("button", { name: /connect/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/mailbox sync is off/i);
  });

  it("buyer on mailboxes sees no enabled connect button", async () => {
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/mailboxes") return Promise.resolve({ data: [mailboxFixture()] });
      throw new Error(`Unexpected GET ${path}`);
    });
    mocks.role = "buyer";

    renderWithQuery(<Mailboxes />);

    expect(await screen.findByText("procurement@harborfresh.com")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /connect/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /disconnect/i })).toBeNull();
    expect(screen.getByText(/admin only/i)).toBeInTheDocument();
  });

  it("copy field falls back when clipboard unavailable", async () => {
    // Subcase 1: navigator.clipboard.writeText present and resolving
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    vi.useFakeTimers();

    const view1 = render(
      <CopyField
        label="Forwarding address"
        value="in+test@ingest.example.com"
        testId="ingest-address"
      />,
    );
    const button = screen.getByRole("button", { name: /copy/i });
    await act(async () => {
      fireEvent.click(button);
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
    Object.defineProperty(navigator, "clipboard", {
      value: undefined,
      configurable: true,
    });
    const execSpy = vi.fn().mockReturnValue(true);
    // eslint-disable-next-line @typescript-eslint/no-deprecated
    document.execCommand = execSpy;

    render(
      <CopyField
        label="Forwarding address"
        value="in+test@ingest.example.com"
        testId="ingest-address"
      />,
    );
    const fallbackButton = screen.getByRole("button", { name: /copy/i });
    fireEvent.click(fallbackButton);

    expect(execSpy).toHaveBeenCalledWith("copy");
    expect(screen.getByText("Copied")).toBeInTheDocument();
  });
});
