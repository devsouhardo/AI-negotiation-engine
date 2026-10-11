import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { useState } from "react";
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
import { ReviewQueue, type ReviewSearch } from "./ReviewQueue";

type ReviewItem = components["schemas"]["ReviewItemOut"];

const tenantId = "11111111-1111-7111-8111-111111111111";
const ITEM_ID = "44444444-4444-7444-8444-444444444444";
const SUPPLIER_ID = "33333333-3333-7333-8333-333333333333";

function review(
  kind: components["schemas"]["ReviewKind"],
  overrides: Partial<ReviewItem> = {},
): ReviewItem {
  return {
    id: `${kind}-id`,
    tenant_id: tenantId,
    kind,
    subject_type: "item_pack",
    subject_id: `${kind}-subject`,
    reason: `${kind}: needs a decision`,
    status: "open",
    resolution: null,
    payload: null,
    resolved_by: null,
    resolved_at: null,
    dedupe_key: `${kind}:dedupe`,
    audience: "buyer",
    created_at: "2026-09-14T00:00:00Z",
    updated_at: "2026-09-14T00:00:00Z",
    age_days: 1,
    subject_summary: null,
    subject_link: null,
    ...overrides,
  };
}

const pack = review("pack_unresolved", {
  subject_id: "pack-case",
  reason: "Normalization requires review: pack_unconfirmed",
  subject_summary: "Nitrile gloves, medium",
  subject_link: { route: "/items/$id", params: { id: ITEM_ID }, search: {}, href: `/items/${ITEM_ID}` },
});
const sender = review("sender_mismatch", {
  subject_type: "document",
  reason: "unauthenticated_headers, lookalike_domain",
  subject_summary: "Invoice from Apex Packaging",
  subject_link: { route: "/documents", params: {}, search: { highlight: "doc-1" }, href: "/documents?highlight=doc-1" },
});
const expiry = review("contract_expiry", {
  subject_type: "contract",
  reason: "contract expires 2026-11-10 (30 days)",
  subject_summary: "CON-11 · Apex Packaging Co",
});

const gloves = {
  id: ITEM_ID,
  tenant_id: tenantId,
  name: "Nitrile gloves, medium",
  base_unit: "each",
  category: null,
  declared_annual_volume: null,
  created_at: "2026-09-01T00:00:00Z",
  updated_at: "2026-09-01T00:00:00Z",
  packs: [
    {
      id: "pack-box",
      canonical_item_id: ITEM_ID,
      tenant_id: tenantId,
      pack_name: "box",
      units_per_pack: "100.000000",
      confirmed: true,
      confirmed_at: "2026-09-12T10:00:00Z",
      confirmed_by: null,
      created_at: "2026-09-01T00:00:00Z",
      updated_at: "2026-09-01T00:00:00Z",
    },
    {
      id: "pack-case",
      canonical_item_id: ITEM_ID,
      tenant_id: tenantId,
      pack_name: "case",
      units_per_pack: null,
      confirmed: false,
      confirmed_at: null,
      confirmed_by: null,
      created_at: "2026-09-01T00:00:00Z",
      updated_at: "2026-09-01T00:00:00Z",
    },
  ],
};

function serve(items: ReviewItem[] | Error): void {
  mocks.GET.mockImplementation((path: string) => {
    if (path === "/review") return items instanceof Error ? Promise.reject(items) : Promise.resolve({ data: items });
    if (path === "/items/{item_id}") return Promise.resolve({ data: gloves });
    if (path === "/suppliers") return Promise.resolve({ data: { items: [{ id: SUPPLIER_ID, name: "Harbor Supplier" }] } });
    if (path === "/settings/display") return Promise.resolve({ data: { timezone: "UTC" } });
    return Promise.resolve({ data: undefined });
  });
}

function client(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
}

function renderWithQuery(ui: ReactElement) {
  return render(<QueryClientProvider client={client()}>{ui}</QueryClientProvider>);
}

const onSearch = vi.fn();

function Harness({ initial }: { initial: ReviewSearch }): ReactElement {
  const [search, setSearch] = useState(initial);
  return (
    <ReviewQueue
      search={search}
      onSearch={(next, options) => {
        onSearch(next, options);
        setSearch(next);
      }}
    />
  );
}

function renderQueue(initial: ReviewSearch = {}) {
  return renderWithQuery(<Harness initial={initial} />);
}

describe("check", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    mocks.POST.mockReset();
    onSearch.mockReset();
  });

  it("lists plain questions grouped by what they block and opens the first", async () => {
    serve([expiry, sender, pack]);
    renderQueue();

    expect(await screen.findByText("3 questions APRON will not guess. Each answer unblocks the work behind it.")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent)).toEqual([
      "Blocks a comparison1",
      "Blocks a document1",
      "Contracts1",
      "How many units are in one pack of Nitrile gloves, medium?",
    ]);
    expect(screen.getByTestId(`review-row-${sender.id}`)).toHaveTextContent("Is this email really from the supplier it names?");
    expect(screen.getByTestId(`review-row-${expiry.id}`)).toHaveTextContent("CON-11 expires in 30 days");
    expect(screen.getByTestId(`review-row-${pack.id}`)).toHaveAttribute("aria-current", "true");
    expect(screen.queryByText(/pack_unresolved|sender_mismatch|contract_expiry/)).toBeNull();
  });

  it("the id param opens that question, subject_type narrows the list, a click selects another", async () => {
    serve([pack, sender]);
    renderQueue({ id: sender.id, subject_type: "document" });

    const detail = await screen.findByTestId("review-detail");
    expect(within(detail).getByRole("heading", { name: "Is this email really from the supplier it names?" })).toBeInTheDocument();
    expect(within(detail).getByText("Invoice from Apex Packaging", { selector: "dd" })).toBeInTheDocument();
    expect(within(detail).getByRole("link", { name: "Open the document" })).toHaveAttribute("href", "/documents?highlight=doc-1");
    expect(screen.queryByTestId(`review-row-${pack.id}`)).toBeNull();
    expect(screen.getByText(/Showing questions about documents/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Show all" }));
    fireEvent.click(await screen.findByTestId(`review-row-${pack.id}`));
    expect(onSearch).toHaveBeenLastCalledWith({ id: pack.id }, undefined);
  });

  it("a pack question shows your confirmed packs, confirms the typed units and opens the next question", async () => {
    serve([pack, sender]);
    mocks.POST.mockImplementation(() => {
      serve([sender]);
      return Promise.resolve({ data: { ...pack, status: "resolved" } });
    });
    renderQueue();

    const detail = await screen.findByTestId("review-detail");
    expect(await within(detail).findByText("1 box = 100 each, confirmed Sep 12, 2026")).toBeInTheDocument();
    expect(within(detail).getByText("1 case = not known yet")).toBeInTheDocument();
    expect(within(detail).getByText(/written to the audit log with your name/)).toBeInTheDocument();

    fireEvent.change(within(detail).getByLabelText("Units per pack"), { target: { value: "1000" } });
    fireEvent.click(within(detail).getByRole("button", { name: "Confirm pack size: 1 case = 1,000 each" }));

    await waitFor(() => {
      expect(mocks.POST).toHaveBeenCalledWith("/review/{item_id}/resolve", {
        params: { path: { item_id: pack.id } },
        body: { action: "confirm_pack", units_per_pack: 1000 },
      });
    });
    expect(onSearch).toHaveBeenLastCalledWith({ id: sender.id }, { replace: true });
    await waitFor(() => {
      expect(screen.queryByTestId(`review-row-${pack.id}`)).toBeNull();
    });
  });

  it("a refused answer brings the question back with the problem title", async () => {
    serve([pack, sender]);
    mocks.POST.mockRejectedValue(new ApiError(422, "review_invalid", "Pack confirmation is not valid", undefined, undefined, undefined));
    renderQueue();

    const detail = await screen.findByTestId("review-detail");
    fireEvent.change(within(detail).getByLabelText("Units per pack"), { target: { value: "10" } });
    fireEvent.click(within(detail).getByRole("button", { name: /^Confirm pack size/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Not saved: Pack confirmation is not valid");
    expect(screen.getByTestId(`review-row-${pack.id}`)).toHaveAttribute("aria-current", "true");
    expect(onSearch).toHaveBeenLastCalledWith({ id: pack.id }, { replace: true });
  });

  it("an empty queue says what fills it", async () => {
    serve([]);
    renderQueue();
    expect(await screen.findByText("Nothing to check")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Bring in documents" })).toHaveAttribute("href", "/documents");
  });

  it("a failed load says why and offers a retry", async () => {
    serve(new Error("The API answered 503"));
    renderQueue();
    expect(await screen.findByRole("alert")).toHaveTextContent("The API answered 503");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("answers", () => {
  beforeEach(() => {
    mocks.GET.mockReset();
    serve([]);
  });

  function answer(item: ReviewItem) {
    const onResolve = vi.fn();
    const view = renderWithQuery(<ResolveAction item={item} onResolve={onResolve} sourceHref="/source" />);
    return { onResolve, view };
  }

  it("tax: before tax in one click, included only with a rate between 0 and 1", () => {
    const { onResolve } = answer(review("tax_unresolved", { subject_type: "quote_line", subject_summary: "Stretch film" }));
    fireEvent.click(screen.getByRole("button", { name: "Price is before tax" }));
    expect(onResolve).toHaveBeenLastCalledWith({ action: "confirm_tax", tax_included: false });

    const included = screen.getByRole("button", { name: "Price includes tax at this rate" });
    expect(included).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tax rate"), { target: { value: "1.5" } });
    expect(included).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Tax rate"), { target: { value: "0.1" } });
    fireEvent.click(included);
    expect(onResolve).toHaveBeenLastCalledWith({ action: "confirm_tax", tax_included: true, tax_rate: "0.1" });
  });

  it("sender: the button names the supplier it files the email under", async () => {
    const { onResolve } = answer(sender);
    await screen.findByRole("option", { name: "Harbor Supplier" });
    expect(screen.getByRole("button", { name: "It is from this supplier" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Supplier"), { target: { value: SUPPLIER_ID } });
    fireEvent.click(screen.getByRole("button", { name: "It is from Harbor Supplier" }));
    expect(onResolve).toHaveBeenLastCalledWith({ action: "attribute_supplier", supplier_id: SUPPLIER_ID });
  });

  it("dismiss needs a reason and sends it trimmed", () => {
    const { onResolve } = answer(review("other", { subject_type: "document" }));
    const dismiss = screen.getByRole("button", { name: "Dismiss with this reason" });
    expect(dismiss).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Dismiss reason"), { target: { value: "  Duplicate invoice  " } });
    fireEvent.click(dismiss);
    expect(onResolve).toHaveBeenLastCalledWith({ action: "discard", reason: "Duplicate invoice" });
  });

  it("a renewal alert acknowledges or records the notice date, and cannot be dismissed", () => {
    const { onResolve, view } = answer(
      review("contract_renewal", {
        subject_type: "contract",
        reason: "notice deadline 2026-10-01 missed, auto-renews 2026-11-10",
        audience: "admin",
      }),
    );
    expect(screen.queryByRole("button", { name: /Dismiss/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge and clear the alert" }));
    expect(onResolve).toHaveBeenLastCalledWith({ action: "acknowledge" });
    const notice = screen.getByRole("button", { name: "Record notice sent" });
    expect(notice).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Notice sent on"), { target: { value: "2026-10-01" } });
    fireEvent.click(notice);
    expect(onResolve).toHaveBeenLastCalledWith({ action: "notice_sent", sent_on: "2026-10-01" });
    view.unmount();

    answer(expiry);
    expect(screen.getByRole("button", { name: "Acknowledge and clear the alert" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Record notice sent" })).toBeNull();
  });

  it("a moved baseline is acknowledged to let the negotiation send again", () => {
    const { onResolve } = answer(review("baseline_changed", { subject_type: "opportunity" }));
    fireEvent.click(screen.getByRole("button", { name: "Acknowledge and allow sending" }));
    expect(onResolve).toHaveBeenLastCalledWith({ action: "acknowledge" });
  });

  it("an unmapped supplier item links to the screen that maps it", () => {
    answer(review("item_match", { subject_type: "catalog_item" }));
    expect(screen.getByRole("link", { name: "Map this item" })).toHaveAttribute("href", "/source");
  });
});
