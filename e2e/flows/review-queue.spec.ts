import type { Page } from "@playwright/test";
import { formatPrice } from "../../apps/web/src/lib/format";
import { test, expect } from "../fixtures";
import { unique, type Api } from "../helpers/api";
import { ReviewPage } from "./pages/review";

// Flow: typed resolutions from the review queue (issues 060, 061). Tests share one seeded tenant in order.

type ReviewItem = {
  id: string;
  kind: string;
  status: string;
  subject_type: string;
  subject_id: string;
  reason: string;
  resolution: Record<string, unknown> | null;
  resolved_by: string | null;
  resolved_at: string | null;
  subject_summary: string | null;
  names: { supplier_name: string | null; sender_address: string | null; proposed_units: string | null };
};
type Comparison = {
  best: { supplier: { name: string }; normalized: { landed_unit_price: string } | null } | null;
  rows: Array<{ supplier: { name: string }; status: string; blocked_reasons: string[] }>;
};
type Pack = { id: string; pack_name: string; units_per_pack: string | null; confirmed: boolean };

async function rfq2031(api: Api): Promise<{ rfqId: string; itemId: string }> {
  const rfqs = await api.json<{ items: Array<{ id: string; title: string }> }>("GET", "/rfqs");
  const rfq = rfqs.items.find((candidate) => candidate.title.startsWith("RFQ-2031"));
  if (rfq === undefined) throw new Error("Seed RFQ-2031 was not found");
  const detail = await api.json<{ lines: Array<{ line_no: number; canonical_item_id: string }> }>("GET", `/rfqs/${rfq.id}`);
  const line = detail.lines.find((candidate) => candidate.line_no === 1);
  if (line === undefined) throw new Error("RFQ-2031 has no first line");
  return { rfqId: rfq.id, itemId: line.canonical_item_id };
}

// Clicks a queue action and waits for its POST: the row leaves the screen optimistically, before the server answers.
async function resolveFrom(page: Page, itemId: string, click: () => Promise<void>): Promise<void> {
  const resolved = page.waitForResponse(
    (response) => response.url().endsWith(`/review/${itemId}/resolve`) && response.request().method() === "POST",
  );
  await click();
  expect((await resolved).ok()).toBe(true);
}

test.describe("review-queue", () => {
  test("confirm a pack from the queue and see the comparison unblock", async ({ buyer, buyerApi }) => {
    const { rfqId, itemId } = await rfq2031(buyerApi);
    const item = await buyerApi.json<{ packs: Pack[] }>("GET", `/items/${itemId}`);
    const casePack = item.packs.find((pack) => pack.pack_name === "case");
    if (casePack === undefined) throw new Error("The gloves item has no case pack");
    expect(casePack.confirmed).toBe(false);

    // The seed normalizes RFQ-2031 inline without routing its blocked Crestline line to review, so a fresh
    // seed has no pack item in the queue (reported as a seed gap). Mapping a new Crestline catalog row to
    // the gloves case pack is a real action that reruns the normalize job, which routes the unconfirmed
    // pack to review exactly as it would for a newly ingested quote.
    const suppliers = await buyerApi.json<{ items: Array<{ id: string; name: string }> }>("GET", "/suppliers?limit=100");
    const crestline = suppliers.items.find((supplier) => supplier.name === "Crestline Distribution");
    if (crestline === undefined) throw new Error("Seed supplier Crestline Distribution was not found");
    await buyerApi.json("POST", "/catalog-items", {
      supplier_id: crestline.id,
      supplier_sku: unique("CR-GLV"),
      description: "Nitrile gloves, medium, case of 10 boxes",
      canonical_item_id: itemId,
      item_pack_id: casePack.id,
    });
    await buyerApi.runJobs();

    const before = await buyerApi.json<Comparison>("GET", `/compare?rfq_id=${rfqId}`);
    expect(before.rows.find((row) => row.supplier.name === "Crestline Distribution")?.blocked_reasons).toContain(
      "pack_unresolved",
    );
    const open = await buyerApi.json<ReviewItem[]>("GET", "/review?status=open&kind=pack_unresolved");
    const packItem = open.find((candidate) => candidate.subject_id === casePack.id);
    if (packItem === undefined) throw new Error("No open pack_unresolved review item for the case pack");
    expect(packItem.subject_type).toBe("item_pack");

    // The seed's case pack holds 1,000 each, unconfirmed (#783): Check asks it as a yes or no,
    // and the yes confirms the stored units without the screen sending a number.
    expect(packItem.names.proposed_units).not.toBeNull();
    const review = new ReviewPage(buyer);
    await buyer.goto(`/review?id=${packItem.id}`);
    const row = buyer.getByTestId(`review-row-${packItem.id}`);
    const detail = review.detail();
    await expect(row).toBeVisible();
    await expect(detail.getByRole("heading", { level: 2 })).toHaveText(/^Is 1 .*case 1,000 each\?$/);
    await resolveFrom(buyer, packItem.id, () => detail.getByRole("button", { name: "Yes, 1 case = 1,000 each" }).click());
    await expect(row).toBeHidden();

    const resolved = await buyerApi.json<ReviewItem>("GET", `/review/${packItem.id}`);
    expect(resolved.status).toBe("resolved");
    expect(resolved.resolution?.action).toBe("confirm_pack");
    expect(resolved.resolved_by).not.toBeNull();
    const after = await buyerApi.json<{ packs: Pack[] }>("GET", `/items/${itemId}`);
    const confirmedPack = after.packs.find((pack) => pack.id === casePack.id);
    expect(confirmedPack?.confirmed).toBe(true);
    expect(Number(confirmedPack?.units_per_pack)).toBe(1000);

    await buyerApi.runJobs();
    await buyer.goto(`/compare?rfqId=${rfqId}`);
    const table = buyer.getByTestId("compare-table");
    await expect(table.getByRole("row", { name: /Crestline Distribution/ })).toContainText("0.470");
    await expect(buyer.getByTestId("best-row")).toContainText("Crestline Distribution");
    await expect(buyer.getByTestId("best-row").getByTestId("best-landed-price")).toHaveText("0.470");
    const comparison = await buyerApi.json<Comparison>("GET", `/compare?rfq_id=${rfqId}`);
    expect(comparison.best?.supplier.name).toBe("Crestline Distribution");
    expect(formatPrice(comparison.best?.normalized?.landed_unit_price ?? null)).toBe("0.470");
  });

  test("a supplier record's Answer opens Check on that supplier's questions", async ({ buyer, buyerApi }) => {
    const suppliers = await buyerApi.json<{ items: Array<{ id: string; name: string }> }>("GET", "/suppliers?limit=100");
    const apex = suppliers.items.find((supplier) => supplier.name === "Apex Packaging Co");
    if (apex === undefined) throw new Error("Seed supplier Apex Packaging Co was not found");
    // The seed's spoofed invoice claims Apex, so it is one of Apex's questions (#800).
    const theirs = await buyerApi.json<ReviewItem[]>("GET", `/review?status=open&supplier_id=${apex.id}`);
    const spoof = theirs.find((candidate) => candidate.subject_summary === "Invoice from Apex Packaging");
    if (spoof === undefined) throw new Error("The seed's sender mismatch is not listed for Apex Packaging Co");
    expect(theirs.every((candidate) => candidate.names.supplier_name === "Apex Packaging Co")).toBe(true);

    await buyer.goto(`/suppliers/${apex.id}`);
    await buyer.getByRole("link", { name: "Answer" }).click();
    await expect(buyer).toHaveURL(new RegExp(`/review\\?review_supplier=${apex.id}`));
    await expect(buyer.getByText(/Showing questions about Apex Packaging Co\./)).toBeVisible();
    await expect(buyer.getByTestId(/^review-row-/)).toHaveCount(theirs.length);
    // Worded with the supplier it claims and the address it came from (#783).
    const row = buyer.getByTestId(`review-row-${spoof.id}`);
    await expect(row).toContainText("Is this email really from Apex Packaging Co?");
    await expect(row).toContainText(`Sent from ${spoof.names.sender_address ?? ""}`);
  });

  test("dismiss an item with a reason records the dismissal, its reason and its audit row", async ({ buyer, buyerApi }) => {
    const open = await buyerApi.json<ReviewItem[]>("GET", "/review?status=open&kind=sender_mismatch");
    const mismatch = open.find((candidate) => candidate.subject_summary === "Invoice from Apex Packaging");
    if (mismatch === undefined) throw new Error("Seed sender-mismatch review item was not found");

    const review = new ReviewPage(buyer);
    await buyer.goto(`/review?id=${mismatch.id}`);
    const row = buyer.getByTestId(`review-row-${mismatch.id}`);
    const detail = review.detail();
    await expect(row).toBeVisible();
    await expect(detail.getByRole("heading", { level: 2 })).toHaveText("Is this email really from Apex Packaging Co?");
    await expect(detail.getByRole("button", { name: /^Dismiss/ })).toBeDisabled();
    await detail.getByLabel("Dismiss reason").fill("Duplicate of a billed invoice");
    await resolveFrom(buyer, mismatch.id, () => detail.getByRole("button", { name: /^Dismiss/ }).click());
    await expect(row).toBeHidden();

    const dismissed = await buyerApi.json<ReviewItem>("GET", `/review/${mismatch.id}`);
    expect(dismissed.status).toBe("dismissed");
    expect(dismissed.resolution).toEqual({ action: "discard", reason: "Duplicate of a billed invoice" });
    expect(dismissed.resolved_by).not.toBeNull();
    expect(dismissed.resolved_at).not.toBeNull();

    await buyer.getByLabel("Status filter").selectOption("dismissed");
    await expect(row).toBeVisible();

    const audit = await buyerApi.json<{ items: Array<{ id: string; action: string; after: Record<string, unknown> | null }> }>(
      "GET",
      `/activity/audit?entity_type=review_item&entity_id=${mismatch.id}`,
    );
    const entry = audit.items.find((candidate) => candidate.action === "review.resolved");
    if (entry === undefined) throw new Error("No review.resolved audit row for the dismissed item");
    expect(entry.after?.status).toBe("dismissed");
    expect(entry.after?.resolution).toEqual({ action: "discard", reason: "Duplicate of a billed invoice" });
    await buyer.goto(`/activity?tab=audit&entity_type=review_item&entity_id=${mismatch.id}`);
    // The row reads words; the action code stays on it for tests and exports.
    await expect(buyer.getByTestId(`audit-row-${entry.id}`)).toHaveAttribute("data-action", "review.resolved");
    await expect(buyer.getByTestId(`audit-row-${entry.id}`)).toContainText("Answered a question");
  });

  test("admin-audience items are hidden from buyers", async ({ buyer, admin, buyerApi, adminApi }) => {
    // CON-11 Apex: the missed renewal notice is raised for admins only. Nothing runs the daily
    // contract_alerts cron in e2e, so queue it for the seeded tenant and drain it here.
    const queued = await adminApi.raw("POST", "/testing/contract-alerts");
    if (queued.status !== 204) throw new Error(`POST /testing/contract-alerts -> ${queued.status}: ${await queued.text()}`);
    await adminApi.runJobs();
    const missed = /notice deadline .* missed/i;
    const adminItems = await adminApi.json<ReviewItem[]>("GET", "/review?status=open");
    expect(adminItems.some((candidate) => missed.test(candidate.reason))).toBe(true);
    const buyerItems = await buyerApi.json<ReviewItem[]>("GET", "/review?status=open");
    expect(buyerItems.some((candidate) => missed.test(candidate.reason))).toBe(false);

    // Check asks it as a question ("Notice deadline passed"); only an admin sees it.
    const asked = /Notice deadline passed/;
    await admin.goto("/review");
    await expect(admin.getByTestId(/^review-row-/).filter({ hasText: asked }).first()).toBeVisible();
    await buyer.goto("/review");
    await expect(buyer.getByRole("heading", { name: "Check", level: 1 })).toBeVisible();
    await expect(buyer.getByTestId(/^review-row-/).filter({ hasText: asked })).toHaveCount(0);
  });

  test("the admin acknowledges a renewal alert", async ({ admin, adminApi }) => {
    const queued = await adminApi.raw("POST", "/testing/contract-alerts");
    if (queued.status !== 204) throw new Error(`POST /testing/contract-alerts -> ${queued.status}: ${await queued.text()}`);
    await adminApi.runJobs();
    const open = await adminApi.json<ReviewItem[]>("GET", "/review?status=open&kind=contract_renewal");
    const renewal = open.find((candidate) => /notice deadline .* missed/i.test(candidate.reason));
    if (renewal === undefined) throw new Error("No open contract_renewal review item after the contract alerts job");
    expect(renewal.subject_summary).toMatch(/CON-11 · /);

    const review = new ReviewPage(admin);
    await admin.goto(`/review?id=${renewal.id}`);
    const row = admin.getByTestId(`review-row-${renewal.id}`);
    const detail = review.detail();
    await expect(row).toBeVisible();
    await expect(row).toContainText("CON-11");
    await expect(detail.getByRole("button", { name: /notice sent/i })).toBeVisible();
    await expect(detail.getByRole("button", { name: /^Dismiss/ })).toHaveCount(0);
    await resolveFrom(admin, renewal.id, () => detail.getByRole("button", { name: /^Acknowledge/ }).click());
    await expect(row).toBeHidden();

    const resolved = await adminApi.json<ReviewItem>("GET", `/review/${renewal.id}`);
    expect(resolved.status).toBe("resolved");
    expect(resolved.resolution).toEqual({ action: "acknowledge" });
    expect(resolved.resolved_by).not.toBeNull();
  });
});
