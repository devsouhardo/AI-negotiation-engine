import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));
vi.mock("@/lib/tenantTime", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/tenantTime")>()),
  useTenantTimezone: () => "UTC",
}));

import { ActivityPage, Route as ActivityRoute } from "./activity";

const run = (id: string, kind: string, status: string) => ({
  id,
  kind,
  model: "model",
  prompt_name: kind,
  prompt_version: "v1",
  status,
  reason: status === "blocked" ? "sender unverified: quarantined" : null,
  block_code: status === "blocked" ? "sender_unverified" : null,
  subject_type: "document",
  subject_id: "doc-1",
  subject_name: "Invoice from Apex Packaging",
  subject_source: "email",
  subject_link: null,
  input_tokens: 1600,
  output_tokens: 380,
  cost_usd: "0.008",
  duration_ms: 1400,
  request_id: "req",
  created_at: "2026-10-12T10:12:02Z",
  steps: [],
  allowed_tools: ["eml_unwrap", "pdf_parse"],
});

const RUNS = [run("run-1", "extract_quote", "ok"), run("run-2", "classify_document", "blocked")];

function answer(path: string, init?: { params?: { path?: { run_id?: string } } }): { data: unknown } {
  switch (path) {
    case "/activity/counts":
      return { data: { runs: 2, audit: 248 } };
    case "/activity/runs":
      return { data: { items: RUNS, total: 2, limit: 50, offset: 0, counts: { all: 2, ok: 1, blocked: 1, error: 0 } } };
    case "/activity/runs/{run_id}":
      return { data: RUNS.find((item) => item.id === init?.params?.path?.run_id) };
    case "/activity/tools":
      return { data: [{ tool: "create_po", agent_may_call: false, requires: "never" }] };
    default:
      throw new Error(`unexpected GET ${path}`);
  }
}

async function renderAt(url: string): Promise<ReturnType<typeof createRouter>> {
  mocks.GET.mockImplementation((path: string, init?: { params?: { path?: { run_id?: string } } }) =>
    Promise.resolve(answer(path, init)),
  );
  const root = createRootRoute();
  const activity = createRoute({
    getParentRoute: () => root,
    path: "/activity",
    validateSearch: ActivityRoute.options.validateSearch,
    component: ActivityPage,
  });
  const router = createRouter({
    routeTree: root.addChildren([activity]),
    history: createMemoryHistory({ initialEntries: [url] }),
  });
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router as never} />
    </QueryClientProvider>,
  );
  await screen.findByRole("heading", { name: "AI activity" });
  return router as never;
}

describe("AI activity screen", () => {
  it("opens a linked run beside the list, and a click on another run opens that one", async () => {
    const router = await renderAt("/activity?run=run-2");

    expect(await screen.findByRole("tab", { name: "Runs 2" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Audit log 248" })).toBeInTheDocument();
    const detail = await screen.findByTestId("run-detail");
    expect(within(detail).getByRole("heading", { name: "Identify a document" })).toBeInTheDocument();
    expect(within(detail).getByRole("note")).toHaveTextContent("Blocked by a safety check.");
    expect(await within(detail).findByText("Unwrap an email and read a PDF. It can never create a purchase order.")).toBeInTheDocument();

    fireEvent.click(within(await screen.findByTestId("run-row-run-1")).getByRole("button"));
    expect(await screen.findByRole("heading", { name: "Read a quote" })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({ run: "run-1" });
  });

  it("drops a result filter it does not know and keeps the job filter", () => {
    const validate = ActivityRoute.options.validateSearch as (search: Record<string, unknown>) => object;
    expect(validate({ run_status: "maybe", run_kind: "draft_ask", run: "", tab: "runs" })).toMatchObject({
      run_status: undefined,
      run_kind: "draft_ask",
      run: undefined,
      tab: undefined,
    });
  });
});
