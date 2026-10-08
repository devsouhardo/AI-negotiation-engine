import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ GET: vi.fn() }));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { AuditList } from "./AuditList";

const NEGOTIATION = "11111111-1111-7111-8111-111111111111";

function row(id: string, action: string, at: string, before: object | null, after: object | null) {
  return {
    id,
    action,
    actor_id: null,
    actor_type: "user",
    before,
    after,
    created_at: at,
    entity_id: NEGOTIATION,
    entity_link: null,
    entity_name: null,
    entity_type: "negotiation",
    job_id: null,
  };
}

describe("AuditList", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
  });

  it("renders audit rows from /activity/audit filtered to the negotiation", async () => {
    mocks.GET.mockResolvedValue({
      data: {
        items: [
          row("b", "negotiation.transition", "2026-10-06T10:01:00Z", { state: "draft" }, {
            state: "targets_set",
            event: "set_target",
          }),
          row("a", "negotiation.create", "2026-10-06T10:00:00Z", null, { state: "draft" }),
        ],
        total: 2,
      },
    });
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <AuditList negotiationId={NEGOTIATION} />
      </QueryClientProvider>,
    );

    const items = await screen.findAllByRole("listitem");
    expect(mocks.GET).toHaveBeenCalledWith("/activity/audit", {
      params: { query: { entity_type: "negotiation", entity_id: NEGOTIATION } },
    });
    expect(items).toHaveLength(2);
    expect(items[0]?.textContent).toContain("Negotiation created");
    expect(items[1]?.textContent).toContain("State draft to targets set");
    expect(screen.queryByText(/No actions yet/)).toBeNull();
  });
});
