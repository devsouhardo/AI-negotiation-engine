import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test, expect } from "../fixtures";
import { unique } from "../helpers/api";
import { DocumentsPage } from "./pages/documents";
import { MappingPage } from "./pages/mapping";

// Flow: presigned upload, column mapping with tax confirmation, import counts, rejected-row download,
// re-import as a no-op, and a quarantined email row leading to its review item (docs/e2e-flows.md rows
// "Upload, map, import CSV" and "Document pipeline and quarantine").
//
// The tests run serially and share one import in order: the admin imports the NetSuite export and saves the mapping (only
// admins create mappings), the buyer downloads its rejected rows, then re-uploads the identical bytes and
// re-imports with the saved mapping. The file starts from a fresh reseed, so the first upload is new and the
// second is a sha256 duplicate of it. The quarantine test reads only seed data.
const FIXTURES = path.resolve(import.meta.dirname, "fixtures");
const CSV = path.join(FIXTURES, "netsuite_po_export.csv");

// The NetSuite export: 1,243 data rows, 3 of them rejected, so 1,240 reach the ledger.
// Counts render grouped ("1,240"), as the import progress shows them.
const fmt = (value: number): string => value.toLocaleString("en-US");
const ROWS_TOTAL = 1243;
const REJECTED = 3;
const ACCEPTED = ROWS_TOTAL - REJECTED;

type ImportRun = {
  id: string;
  document_id: string;
  mapping_id: string;
  status: string;
  rows_total: number;
  inserted: number;
  updated: number;
  skipped: number;
  rejected: number;
};
type ImportReport = { status: string; counts: Record<string, number>; by_reason: Record<string, number> };
type DocumentRead = { id: string; filename: string | null; sha256: string; size: number; source: string; status: string };
type ImportMapping = { id: string; name: string; template: string; tax_convention: string; column_map: Record<string, string> };

test.describe.configure({ mode: "serial" });

test.describe("documents-import", () => {
  let csvId = "";
  let mappingName = "";
  let firstRun: ImportRun | undefined;

  test("presigned upload, map columns, confirm tax, import 1,243 rows with 3 rejected", async ({ admin, adminApi }) => {
    const documents = new DocumentsPage(admin);
    const mapping = new MappingPage(admin);
    const bytes = await readFile(CSV);

    await documents.goto();
    // Presigned upload: the API hands out a URL, the browser PUTs the bytes straight to object storage,
    // then POST /documents finalizes. The file never passes through the API.
    const presigned = admin.waitForResponse(
      (response) => new URL(response.url()).pathname === "/uploads" && response.request().method() === "POST",
    );
    const put = admin.waitForResponse((response) => response.request().method() === "PUT");
    csvId = await documents.upload(CSV);
    const { upload_url } = (await (await presigned).json()) as { upload_url: string };
    const putResponse = await put;
    expect(putResponse.url()).toBe(upload_url);
    expect(putResponse.ok()).toBe(true);

    await documents.waitForMapRedirect();
    await expect(admin).toHaveURL(new RegExp(`/documents/${csvId}/map$`));
    const stored = await adminApi.json<DocumentRead>("GET", `/documents/${csvId}`);
    expect(stored).toMatchObject({
      filename: "netsuite_po_export.csv",
      size: bytes.length,
      sha256: createHash("sha256").update(bytes).digest("hex"),
      source: "upload",
    });

    // Required targets unmapped: nothing can start. The button names every data row in the file.
    const start = admin.getByRole("button", { name: `Start import · ${fmt(ROWS_TOTAL)} rows`, exact: true });
    await expect(start).toBeDisabled();
    await mapping.mapColumn("PO number", "PO Number");
    await mapping.mapColumn("Order date", "Order Date");
    await mapping.mapColumn("Supplier name", "Vendor");
    await mapping.mapColumn("Description", "Description");
    await mapping.mapColumn("Quantity", "Qty");
    await mapping.mapColumn("Unit price", "Rate");
    await mapping.mapColumn("Currency", "Currency");
    // Every column mapped, but prices cannot be imported until the tax convention is confirmed.
    await expect(admin.getByText("Choose a tax convention to continue.")).toBeVisible();
    await expect(start).toBeDisabled();
    await mapping.chooseTaxConvention("exclusive");
    await expect(start).toBeEnabled();
    mappingName = unique("docimport-po");
    await mapping.setMappingName(mappingName);
    await mapping.startImport();
    await adminApi.runJobs();

    const saved = (await adminApi.json<ImportMapping[]>("GET", "/import-mappings")).find((m) => m.name === mappingName);
    expect(saved).toMatchObject({ template: "po", tax_convention: "exclusive" });

    const runs = await adminApi.json<ImportRun[]>("GET", `/imports?document_id=${csvId}`);
    expect(runs).toHaveLength(1);
    firstRun = runs[0];
    expect(firstRun).toMatchObject({ status: "done", mapping_id: saved?.id, rows_total: ROWS_TOTAL, rejected: REJECTED });
    if (firstRun === undefined) throw new Error("No import run was recorded for the CSV upload");
    expect(firstRun.inserted + firstRun.updated + firstRun.skipped).toBe(ACCEPTED);
    const report = await adminApi.json<ImportReport>("GET", `/imports/${firstRun.id}`);
    expect(report.status).toBe("done");
    expect(report.counts).toMatchObject({ rows: ROWS_TOTAL, rejected: REJECTED });
    expect(Object.values(report.by_reason).reduce((sum, n) => sum + n, 0)).toBe(REJECTED);

    await documents.goto();
    const row = documents.rowById(csvId);
    await expect(row).toContainText(`${fmt(firstRun.inserted + firstRun.updated)} rows imported`);
    // The breakdown and the rejected rows live in the document's detail pane.
    await row.getByRole("button").first().click();
    const detail = admin.getByTestId("document-detail");
    await expect(detail).toContainText(
      `${fmt(firstRun.inserted)} new · ${fmt(firstRun.updated)} updated · ${fmt(firstRun.skipped)} skipped · ${fmt(REJECTED)} rejected`,
    );
    await expect(detail.getByText("Download rejected rows")).toBeVisible();
    // A purchase order import adds prices, so the success line links to them.
    await expect(detail.getByRole("link", { name: "See new price history" })).toBeVisible();
  });

  test("quarantined email row links to its review item", async ({ buyer, buyerApi }) => {
    // The seed's spoofed Apex billing email: visible From and header From disagree, so it is quarantined.
    const quarantined = await buyerApi.json<{ items: DocumentRead[] }>("GET", "/documents?status=quarantined");
    const spoof = quarantined.items.find((d) => d.filename === "apex_pack_billing_invoice.eml");
    if (spoof === undefined) throw new Error("The seeded quarantined spoof email was not found");
    expect(spoof.source).toBe("email");
    const review = await buyerApi.json<Array<{ id: string; kind: string; subject_type: string; subject_id: string; status: string; reason: string | null }>>(
      "GET",
      "/review?kind=sender_mismatch",
    );
    const item = review.find((r) => r.subject_type === "document" && r.subject_id === spoof.id);
    expect(item?.status).toBe("open");

    const documents = new DocumentsPage(buyer);
    await documents.goto();
    await expect(buyer.getByRole("heading", { name: "Documents" })).toBeVisible();
    await expect(buyer.getByTestId("documents-table")).toBeVisible();
    await buyer.locator("summary", { hasText: /^Filter/ }).click();
    await buyer.getByLabel("Status filter").selectOption("quarantined");
    await buyer.keyboard.press("Escape");
    await expect(buyer).toHaveURL(/status=quarantined/);

    const row = documents.rowById(spoof.id);
    await expect(row).toContainText("apex_pack_billing_invoice.eml");
    await expect(row).toContainText("Held for safety");
    await row.getByRole("link", { name: "Review sender" }).click();
    await buyer.waitForURL(/\/review\?id=/);
    await expect(buyer.getByRole("heading", { name: "Check", level: 1 })).toBeVisible();

    // Check opens its review item, and the item's detail links back to this document.
    if (item === undefined) throw new Error("The spoof email has no sender_mismatch review item");
    const detail = buyer.getByTestId("review-detail");
    await expect(detail).toBeVisible();
    await expect(detail.getByRole("link", { name: /^Open the document/ })).toHaveAttribute(
      "href",
      new RegExp(spoof.id),
    );
  });

  test("rejected rows download as a CSV of the original columns plus a reason", async ({ buyer, buyerApi }) => {
    if (firstRun === undefined) throw new Error("The import test did not record a run");
    const runId = firstRun.id;
    const header = "PO Number,Order Date,Vendor,Vendor SKU,Description,Qty,Rate,Currency,reason";

    // The API record: the header, then exactly the three rejected rows, each with its reason.
    const res = await buyerApi.raw("GET", `/imports/${runId}/rejected.csv`, undefined, { accept: "text/csv" });
    expect(res.status).toBe(200);
    expect(res.headers.get("content-type")).toContain("text/csv");
    const fromApi = (await res.text()).trim().split(/\r?\n/);
    expect(fromApi[0]).toBe(header);
    expect(fromApi).toHaveLength(REJECTED + 1);
    const report = await buyerApi.json<ImportReport>("GET", `/imports/${runId}`);
    for (const line of fromApi.slice(1)) {
      const reason = line.split(",").at(-1) ?? "";
      expect(Object.keys(report.by_reason)).toContain(reason);
    }

    // The screen: the link in the document's detail pane downloads that same file.
    const documents = new DocumentsPage(buyer);
    await documents.goto();
    const download = buyer.waitForEvent("download", { timeout: 10_000 });
    await documents.rowById(csvId).getByRole("button").first().click();
    await buyer.getByTestId("document-detail").getByText("Download rejected rows").click();
    const file = await download;
    expect(file.suggestedFilename()).toMatch(/\.csv$/);
    const filePath = await file.path();
    const downloaded = (await readFile(filePath, "utf8")).trim().split(/\r?\n/);
    expect(downloaded).toEqual(fromApi);
  });

  test("re-importing the same file is a no-op", async ({ buyer, buyerApi }) => {
    if (firstRun === undefined) throw new Error("The import test did not record a run");
    const documents = new DocumentsPage(buyer);

    // Same bytes: the upload dedupes by sha256 and hands back the first document (200, not 201).
    await documents.goto();
    const finalized = buyer.waitForResponse(
      (response) => new URL(response.url()).pathname === "/documents" && response.request().method() === "POST",
    );
    const duplicateId = await documents.upload(CSV);
    expect((await finalized).status()).toBe(200);
    expect(duplicateId).toBe(csvId);
    await documents.waitForMapRedirect();
    await expect(buyer).toHaveURL(new RegExp(`/documents/${csvId}/map$`));

    // The buyer reuses the saved mapping; picking it still leaves the tax convention to confirm.
    const start = buyer.getByRole("button", { name: /^start import/i });
    await expect(start).toBeDisabled();
    await buyer.getByLabel("Saved mapping").selectOption({ label: mappingName });
    await expect(buyer.getByText("Suggested mapping shown.", { exact: false })).toBeVisible();
    await expect(start).toBeDisabled();
    // The radio is a visually hidden input inside its chip ("Exclusive: Without tax").
    await buyer.getByRole("radio", { name: /exclusive/i }).check({ force: true });

    const started = buyer.waitForResponse(
      (response) => new URL(response.url()).pathname === "/imports" && response.request().method() === "POST",
    );
    await start.click();
    const startedResponse = await started;
    expect(startedResponse.status()).toBe(202);
    const second = (await startedResponse.json()) as ImportRun;
    // Reused, not a second mapping: the per-mapping row hashes are what make this a no-op.
    expect(second).toMatchObject({ document_id: csvId, mapping_id: firstRun.mapping_id, status: "queued" });
    await buyer.waitForURL(new RegExp(`/documents\\?highlight=${csvId}$`));
    await expect(documents.rowById(csvId)).toBeVisible();
    await buyerApi.runJobs();

    const runs = await buyerApi.json<ImportRun[]>("GET", `/imports?document_id=${csvId}`);
    expect(runs).toHaveLength(2);
    const rerun = runs.find((r) => r.id === second.id);
    expect(rerun).toMatchObject({
      status: "done",
      rows_total: ROWS_TOTAL,
      inserted: 0,
      updated: 0,
      skipped: ACCEPTED,
      rejected: REJECTED,
    });
    const report = await buyerApi.json<ImportReport>("GET", `/imports/${second.id}`);
    expect(report.status).toBe("done");
    expect(report.counts).toEqual({ rows: ROWS_TOTAL, inserted: 0, updated: 0, skipped: ACCEPTED, rejected: REJECTED });
    // The first run's record is untouched.
    expect(runs.find((r) => r.id === firstRun?.id)).toEqual(firstRun);

    await documents.goto();
    const row = documents.rowById(csvId);
    await expect(row).toContainText("Nothing new");
    await row.getByRole("button").first().click();
    const detail = buyer.getByTestId("document-detail");
    await expect(detail).toContainText(`Nothing new · ${fmt(ACCEPTED)} rows already imported`);
    await expect(detail).toContainText(`0 new · 0 updated · ${fmt(ACCEPTED)} skipped · ${fmt(REJECTED)} rejected`);
  });
});
