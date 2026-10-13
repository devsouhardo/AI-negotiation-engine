import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({ GET: vi.fn(), PUT: vi.fn(), POST: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/auth", () => ({ useRole: () => "admin", isAdmin: (role: string | undefined) => role === "admin" }));
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));
vi.mock("@tanstack/react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-router")>()),
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { DigestPage } from "@/routes/digest";

import { DigestFrame } from "./DigestFrame";
import { DigestSettings, NOT_SET_UP_NOTE, TENANT_OFF_NOTE, type DigestSettingsProps } from "./DigestSettings";

type Settings = components["schemas"]["DigestSettingsOut"];

const preview = {
  from_address: "Ledgercross <digest@ledgercross.example>",
  to: "lena.fischer@harborfresh.example",
  subject: "5 savings worth 45,200.00 USD a year · 1 approval waiting",
  week: "Oct 5 to Oct 11, 2026",
  html: "<!doctype html><html><body><b>Waiting on you</b></body></html>",
  text: "Subject: 5 savings",
  has_content: true,
};

const on: Settings = {
  digest_opt_out: false,
  tenant_digest_enabled: true,
  send_test_available: true,
  to: "lena.fischer@harborfresh.example",
  next_send_at: "2026-10-19T07:00:00Z",
};

function renderSettings(props: Partial<DigestSettingsProps>) {
  const handlers = { onReceive: vi.fn(), onSendTest: vi.fn() };
  const view = render(
    <DigestSettings
      settings={on}
      isAdmin={false}
      timezone="UTC"
      sending={false}
      sendTestState={null}
      {...handlers}
      {...props}
    />,
  );
  return { ...handlers, ...view };
}

describe("digest preview", () => {
  it("reads like the email: header fields as text, the body in a sandboxed frame", () => {
    render(<DigestFrame preview={preview} />);

    expect(screen.getByText("Ledgercross <digest@ledgercross.example>")).toBeInTheDocument();
    expect(screen.getByText("lena.fischer@harborfresh.example")).toBeInTheDocument();
    expect(screen.getByTestId("digest-subject")).toHaveTextContent(preview.subject);
    expect(screen.getByText("Oct 5 to Oct 11, 2026")).toBeInTheDocument();
    const frame = screen.getByTitle("Weekly digest preview");
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(frame).toHaveAttribute("srcdoc", preview.html);
    // The email HTML never enters the app DOM directly (only the frame's srcdoc holds it).
    expect(document.querySelector("b")).toBeNull();
  });

  it("a sender that is not set up says so instead of an address", () => {
    render(<DigestFrame preview={{ ...preview, from_address: null }} />);
    expect(screen.getByText("· sender not set up in this deployment")).toBeInTheDocument();
  });

  it("a digest with nothing in it says so and offers documents", () => {
    render(<DigestFrame preview={{ ...preview, has_content: false }} />);
    expect(screen.getByText("Nothing to report yet.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents");
    expect(screen.queryByTitle("Weekly digest preview")).toBeNull();
  });
});

describe("your digest", () => {
  it("the switch is on with the next send, and turning it off reports false", () => {
    const { onReceive } = renderSettings({});
    const toggle = screen.getByRole("switch", { name: "Send me the Monday digest" });
    expect(toggle).toBeChecked();
    expect(toggle).toHaveAccessibleDescription(
      "Next: Monday Oct 19, 07:00, to lena.fischer@harborfresh.example",
    );
    fireEvent.click(toggle);
    expect(onReceive).toHaveBeenCalledWith(false);
  });

  it("turned off for me says so", () => {
    renderSettings({ settings: { ...on, digest_opt_out: true, next_send_at: null } });
    expect(screen.getByRole("switch", { name: "Send me the Monday digest" })).not.toBeChecked();
    expect(screen.getByText("Off. You will not receive the Monday digest.")).toBeInTheDocument();
  });

  it("off for the workspace disables the switch; only an admin gets Open Setup", () => {
    const off = { ...on, tenant_digest_enabled: false, next_send_at: null };
    const { rerender } = renderSettings({ settings: off });
    expect(screen.getByRole("switch", { name: "Send me the Monday digest" })).toBeDisabled();
    expect(screen.getByText(TENANT_OFF_NOTE)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Open Setup" })).toBeNull();

    rerender(
      <DigestSettings
        settings={off}
        isAdmin
        timezone="UTC"
        sending={false}
        sendTestState={null}
        onReceive={vi.fn()}
        onSendTest={vi.fn()}
      />,
    );
    expect(screen.getByRole("link", { name: "Open Setup" })).toHaveAttribute("href", "/setup");
    expect(screen.getByText("Off for everyone.")).toBeInTheDocument();
  });

  it("send test is admin only, says when it went, and says why it cannot when email is not set up", () => {
    const { onSendTest, rerender } = renderSettings({});
    expect(screen.queryByRole("button", { name: /send test to me/i })).toBeNull();

    const admin = (settings: Settings, sendTestState: DigestSettingsProps["sendTestState"]) => (
      <DigestSettings
        settings={settings}
        isAdmin
        timezone="UTC"
        sending={false}
        sendTestState={sendTestState}
        onReceive={vi.fn()}
        onSendTest={onSendTest}
      />
    );
    rerender(admin(on, { tone: "ok", text: "Sent at 10:14" }));
    fireEvent.click(screen.getByRole("button", { name: "Send test to me" }));
    expect(onSendTest).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Sent at 10:14")).toHaveClass("text-ok");
    expect(screen.getByRole("link", { name: "Change in Setup" })).toHaveAttribute("href", "/setup");

    rerender(admin({ ...on, send_test_available: false }, null));
    expect(screen.getByRole("button", { name: "Send test to me" })).toBeDisabled();
    expect(screen.getByText(NOT_SET_UP_NOTE)).toBeInTheDocument();
  });
});

describe("digest screen", () => {
  it("a failed rebuild keeps the last preview and says when it was built", async () => {
    mocks.GET.mockImplementation((path: string) =>
      path === "/me/digest" ? Promise.resolve({ data: on }) : Promise.reject(new Error("offline")),
    );
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["digest-preview"], preview, { updatedAt: Date.parse("2026-01-12T10:02:00Z") });
    render(
      <QueryClientProvider client={client}>
        <DigestPage />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByText(
        "Couldn't rebuild the preview: no answer from the server. Showing the one built at 10:02.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTitle("Weekly digest preview")).toBeInTheDocument();
    expect(await screen.findByRole("switch", { name: "Send me the Monday digest" })).toBeChecked();
  });
});
