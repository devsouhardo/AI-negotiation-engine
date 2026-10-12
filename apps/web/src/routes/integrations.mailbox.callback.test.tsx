import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  post: vi.fn(),
  navigate: vi.fn(),
  search: { current: {} satisfies Record<string, string | undefined> },
}));

vi.mock("@/lib/apiClient", () => ({ apiClient: { POST: mocks.post } }));
vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: object) => ({
    ...options,
    useSearch: () => mocks.search.current,
  }),
  useNavigate: () => mocks.navigate,
  Link: ({ to, children }: { to: string; children: ReactNode }) => <a href={to}>{children}</a>,
}));

import { Route, STATE_KEY } from "./integrations.mailbox.callback";

function renderCallback() {
  const Component = (Route as unknown as { component: () => ReactElement })
    .component;
  return render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { mutations: { retry: false } } })
      }
    >
      <Component />
    </QueryClientProvider>,
  );
}

describe("mailbox callback", () => {
  beforeEach(() => {
    mocks.post.mockReset();
    globalThis.sessionStorage.clear();
  });

  it("forwards the code once, not twice, because the code is single use", async () => {
    globalThis.sessionStorage.setItem(STATE_KEY, "state-1");
    mocks.search.current = { code: "code-1", state: "state-1" };
    mocks.post.mockResolvedValue({ data: { id: "mailbox-1" } });

    renderCallback();

    await waitFor(() => {
      expect(mocks.post).toHaveBeenCalledTimes(1);
    });
    expect(mocks.post).toHaveBeenCalledWith("/mailboxes/callback", {
      body: { code: "code-1", state: "state-1" },
    });
    expect(globalThis.sessionStorage.getItem(STATE_KEY)).toBeNull();
  });

  // Login CSRF: an attacker's code opened by an admin must not connect the
  // attacker's mailbox to the admin's tenant.
  it.each([
    { name: "a different state", stored: "state-1", state: "attacker" },
    { name: "no stored state", stored: null, state: "state-1" },
    { name: "no state in the url", stored: "state-1", state: undefined },
  ])("sends nothing on $name", async ({ stored, state }) => {
    if (stored !== null) globalThis.sessionStorage.setItem(STATE_KEY, stored);
    mocks.search.current = { code: "code-1", state };

    renderCallback();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      /did not come from a connect started in this browser/,
    );
    expect(mocks.post).not.toHaveBeenCalled();
  });

  it("sends nothing when Nylas reported an error", async () => {
    mocks.search.current = { error: "access_denied" };

    renderCallback();

    expect(await screen.findByText(/access_denied/)).toBeInTheDocument();
    expect(mocks.post).not.toHaveBeenCalled();
  });
});
