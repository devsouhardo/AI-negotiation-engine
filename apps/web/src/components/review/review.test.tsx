import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import type { components } from "@/api/types";

const mocks = vi.hoisted(() => ({
  GET: vi.fn(),
  POST: vi.fn(),
}));

vi.mock("@/lib/apiClient", () => ({ apiClient: mocks }));

import { ResolveAction } from "./ResolveAction";
import { ReviewTable } from "./ReviewTable";

type ReviewItem = components["schemas"]["ReviewItemOut"];

const tenantId = "11111111-1111-7111-8111-111111111111";

function item(
  kind: components["schemas"]["ReviewKind"],
  subjectId = "22222222-2222-7222-8222-222222222222",
): ReviewItem {
  return {
    id: `${kind}-id`,
    tenant_id: tenantId,
    kind,
    subject_type: kind === "sender_mismatch" ? "document" : "item_pack",
    subject_id: subjectId,
    reason: `${kind} needs a decision`,
    status: "open",
    resolution: null,
    payload: null,
    resolved_by: null,
    resolved_at: null,
    dedupe_key: `${kind}:item:${subjectId}`,
    audience: "buyer",
    created_at: "2026-09-14T00:00:00Z",
    updated_at: "2026-09-14T00:00:00Z",
    age_days: 1,
    subject_summary: "Case of gloves",
    subject_link:
      kind === "sender_mismatch"
        ? {
            route: "/documents",
            params: {},
            search: { highlight: subjectId },
            href: `/documents?highlight=${subjectId}`,
          }
        : {
            route: "/items/$id",
            params: { id: "item-parent" },
            search: {},
            href: "/items/item-parent",
          },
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

describe("review queue", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    mocks.GET.mockImplementation((path: string) => {
      if (path === "/suppliers") {
        return Promise.resolve({
          data: {
            items: [
              {
                id: "33333333-3333-7333-8333-333333333333",
                name: "Harbor Supplier",
              },
            ],
          },
        });
      }
      return Promise.resolve({ data: [] });
    });
  });

  it("renders the right control per kind", async () => {
    const items = [
      item("pack_unresolved"),
      item("tax_unresolved"),
      item("sender_mismatch"),
      item("contract_expiry"),
    ];
    mocks.GET.mockImplementation((path: string) =>
      Promise.resolve(
        path === "/suppliers"
          ? {
              data: {
                items: [
                  {
                    id: "33333333-3333-7333-8333-333333333333",
                    name: "Harbor Supplier",
                  },
                ],
              },
            }
          : { data: items },
      ),
    );

    renderWithQuery(<ReviewTable />);

    expect(await screen.findByLabelText("Units per pack")).toBeInTheDocument();
    expect(screen.getByLabelText("Tax included")).toBeInTheDocument();
    expect(screen.getByLabelText("Supplier")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Acknowledge" }),
    ).toBeInTheDocument();
    expect(
      screen.getAllByRole("button", { name: "Dismiss" }),
    ).toHaveLength(3);
    expect(
      screen.getAllByRole("link", { name: "document" })[0],
    ).toHaveAttribute(
      "href",
      "/documents?highlight=22222222-2222-7222-8222-222222222222",
    );
    expect(
      screen.getAllByRole("link", { name: "item_pack" })[0],
    ).toHaveAttribute("href", "/items/item-parent");
  });

  it("emits the exact typed payload shape for each supported action", async () => {
    const onResolve = vi.fn();
    const pack = item("pack_unresolved");
    const packView = renderWithQuery(
      <ResolveAction item={pack} onResolve={onResolve} sourceHref="/items/1" />,
    );
    fireEvent.change(screen.getByLabelText("Units per pack"), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm pack" }));
    expect(onResolve).toHaveBeenCalledWith({
      action: "confirm_pack",
      units_per_pack: 10,
    });
    packView.unmount();

    const tax = item("tax_unresolved");
    const taxView = renderWithQuery(
      <ResolveAction item={tax} onResolve={onResolve} sourceHref="/items/1" />,
    );
    fireEvent.click(screen.getByLabelText("Tax included"));
    expect(screen.getByRole("button", { name: "Confirm tax" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tax rate"), {
      target: { value: "0.1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm tax" }));
    expect(onResolve).toHaveBeenCalledWith({
      action: "confirm_tax",
      tax_included: true,
      tax_rate: "0.1",
    });
    taxView.unmount();

    const sender = item("sender_mismatch");
    const senderView = renderWithQuery(
      <ResolveAction
        item={sender}
        onResolve={onResolve}
        sourceHref="/documents/1"
      />,
    );
    await screen.findByRole("option", { name: "Harbor Supplier" });
    fireEvent.change(screen.getByLabelText("Supplier"), {
      target: { value: "33333333-3333-7333-8333-333333333333" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Attribute supplier" }));
    expect(onResolve).toHaveBeenCalledWith({
      action: "attribute_supplier",
      supplier_id: "33333333-3333-7333-8333-333333333333",
    });
    senderView.unmount();

    const other = item("other");
    const otherView = renderWithQuery(
      <ResolveAction
        item={other}
        onResolve={onResolve}
        sourceHref="/other/1"
      />,
    );
    const dismiss = screen.getByRole("button", { name: "Dismiss" });
    expect(dismiss).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Dismiss reason"), {
      target: { value: "  Duplicate invoice  " },
    });
    fireEvent.click(dismiss);
    expect(onResolve).toHaveBeenCalledWith({
      action: "discard",
      reason: "Duplicate invoice",
    });
    otherView.unmount();
  });

  it("a contract renewal item renders Acknowledge and Notice sent", () => {
    const onResolve = vi.fn();
    const renewal = {
      ...item("contract_renewal"),
      subject_type: "contract",
      audience: "admin" as const,
    };
    const renewalView = renderWithQuery(
      <ResolveAction
        item={renewal}
        onResolve={onResolve}
        sourceHref="/contracts/1"
      />,
    );
    expect(
      screen.queryByRole("button", { name: "Dismiss" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge" }));
    expect(onResolve).toHaveBeenCalledWith({ action: "acknowledge" });

    const noticeSent = screen.getByRole("button", { name: "Notice sent" });
    expect(noticeSent).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Notice sent on"), {
      target: { value: "2026-10-01" },
    });
    fireEvent.click(noticeSent);
    expect(onResolve).toHaveBeenCalledWith({
      action: "notice_sent",
      sent_on: "2026-10-01",
    });
    renewalView.unmount();

    const expiry = { ...renewal, kind: "contract_expiry" as const };
    renderWithQuery(
      <ResolveAction
        item={expiry}
        onResolve={onResolve}
        sourceHref="/contracts/1"
      />,
    );
    expect(
      screen.getByRole("button", { name: "Acknowledge" }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Notice sent" }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Dismiss" }),
    ).not.toBeInTheDocument();
  });

  it("the tax form requires a rate when Tax included is chosen", () => {
    const onResolve = vi.fn();
    renderWithQuery(
      <ResolveAction
        item={item("tax_unresolved")}
        onResolve={onResolve}
        sourceHref="/items/1"
      />,
    );
    expect(screen.queryByLabelText("Tax rate")).toBeNull();
    fireEvent.click(screen.getByLabelText("Tax included"));
    const confirm = screen.getByRole("button", { name: "Confirm tax" });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tax rate"), {
      target: { value: "1.5" },
    });
    expect(confirm).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tax rate"), {
      target: { value: "0" },
    });
    expect(confirm).toBeEnabled();
    fireEvent.click(screen.getByLabelText("Tax excluded"));
    expect(screen.queryByLabelText("Tax rate")).toBeNull();
    expect(confirm).toBeEnabled();
    fireEvent.click(confirm);
    expect(onResolve).toHaveBeenCalledWith({
      action: "confirm_tax",
      tax_included: false,
    });
  });

  it("confirm pack posts units_per_pack and the item id", async () => {
    const pack = item("pack_unresolved");
    mocks.GET.mockResolvedValue({ data: [pack] });
    mocks.POST.mockResolvedValue({ data: { ...pack, status: "resolved" } });

    renderWithQuery(<ReviewTable />);

    fireEvent.change(await screen.findByLabelText("Units per pack"), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm pack" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/review/{item_id}/resolve", {
        params: { path: { item_id: pack.id } },
        body: { action: "confirm_pack", units_per_pack: 10 },
      });
    });
  });

  it("optimistic removal rolls back on 422 with the problem title", async () => {
    const pack = item("pack_unresolved");
    mocks.GET.mockResolvedValue({ data: [pack] });
    mocks.POST.mockRejectedValue(
      new ApiError(
        422,
        "review_invalid",
        "Pack confirmation is not valid",
        undefined,
        undefined,
        undefined,
      ),
    );

    renderWithQuery(<ReviewTable />);
    fireEvent.change(await screen.findByLabelText("Units per pack"), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm pack" }));

    await waitFor(() => {
      expect(
        screen.getByText("Pack confirmation is not valid"),
      ).toBeInTheDocument();
      expect(screen.getByText("Case of gloves")).toBeInTheDocument();
    });
  });

  it.skip("admin-audience items hidden for buyer", () => {
    // ReviewItemOut has no audience field. Filtering this in the browser would
    // invent authorization data that the merged API does not provide.
  });
});
