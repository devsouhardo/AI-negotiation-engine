import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { describe, expect, it, vi } from "vitest";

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
}));

import { Route } from "./integrations.mailbox.callback";

function renderCallback() {
  const Component = (Route as unknown as { component: () => ReactElement })
    .component;
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { mutations: { retry: false } } })}
    >
      <Component />
    </QueryClientProvider>,
  );
}

describe("mailbox callback", () => {
  it("forwards the code once, not twice, because the code is single use", async () => {
    mocks.search.current = { code: "code-1", state: "state-1" };
    mocks.post.mockResolvedValue({ data: { id: "mailbox-1" } });

    renderCallback();

    await waitFor(() => {
      expect(mocks.post).toHaveBeenCalledTimes(1);
    });
    expect(mocks.post).toHaveBeenCalledWith("/mailboxes/callback", {
      body: { code: "code-1", state: "state-1" },
    });
  });

  it("sends nothing when Nylas reported an error", async () => {
    mocks.post.mockClear();
    mocks.search.current = { error: "access_denied" };

    renderCallback();

    expect(await screen.findByText(/access_denied/)).toBeInTheDocument();
    expect(mocks.post).not.toHaveBeenCalled();
  });
});
