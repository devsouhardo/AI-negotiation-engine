import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";

import {
  documentGroup,
  isRetryable,
  documentReason,
  documentSteps,
  fitsKind,
  isInFlight,
  kindMismatchMessage,
  reviewSearch,
  rowStatus,
  typeSource,
  uploadChoice,
} from "./documentPipeline";

type Document = components["schemas"]["DocumentRead"];
type ImportRun = components["schemas"]["ImportRunRead"];

const T0 = Date.parse("2026-10-11T10:02:11Z");
const at = (seconds: number): string => new Date(T0 + seconds * 1000).toJSON();

function doc(overrides: Partial<Document> = {}): Document {
  return {
    id: "d1",
    tenant_id: "t1",
    storage_key: "t/t1/quote.pdf",
    filename: "quote.pdf",
    display_name: "quote.pdf",
    supplier_match: null,
    columns_to_map: null,
    mime: "application/pdf",
    size: 1200,
    sha256: "a".repeat(64),
    source: "upload",
    supplier_id: null,
    kind: "quote",
    status: "classified",
    parent_document_id: null,
    message_id: null,
    raw_deleted_at: null,
    meta: {},
    created_at: at(0),
    updated_at: at(0),
    ...overrides,
  };
}

const csv = (overrides: Partial<Document> = {}): Document =>
  doc({ filename: "po.csv", display_name: "po.csv", mime: "text/csv", kind: "po", ...overrides });

function run(status: string): ImportRun {
  return {
    id: "r1",
    tenant_id: "t1",
    document_id: "d1",
    mapping_id: "m1",
    job_id: null,
    status,
    rows_total: 1243,
    inserted: 1240,
    updated: 0,
    skipped: 0,
    rejected: 3,
    started_at: at(60),
    finished_at: status === "done" ? at(70) : null,
    error: null,
  };
}

const stage = (status: string, start: number, end?: number) => ({
  status,
  started_at: at(start),
  finished_at: end === undefined ? null : at(end),
  error: null,
});

const file = (name: string, type = ""): File => new File(["x"], name, { type });

describe("type picker", () => {
  it("each type accepts only the files the API takes for it", () => {
    expect(fitsKind(file("q.pdf", "application/pdf"), "quote")).toBe(true);
    expect(fitsKind(file("q.csv", "text/csv"), "quote")).toBe(false);
    expect(fitsKind(file("po.xlsx"), "po")).toBe(true);
    expect(fitsKind(file("po.pdf"), "po")).toBe(false);
    expect(fitsKind(file("inv.pdf"), "invoice")).toBe(true);
    expect(fitsKind(file("inv.xls"), "invoice")).toBe(true);
    expect(fitsKind(file("c.xlsx"), "contract")).toBe(false);
    expect(fitsKind(file("items.csv"), "item_list")).toBe(true);
    // An email is split into attachments, so it only goes in as Not sure.
    expect(fitsKind(file("mail.eml", "message/rfc822"), "quote")).toBe(false);
    expect(fitsKind(file("mail.eml", "message/rfc822"), undefined)).toBe(true);
  });

  it("an unsupported file is left to the upload's own message", () => {
    expect(fitsKind(file("notes.txt", "text/plain"), "quote")).toBe(true);
  });

  it("explains a mismatch in words with the way out", () => {
    expect(kindMismatchMessage(file("catalog_2026.pdf"), "item_list")).toBe(
      "Item lists come in as CSV or XLSX. Switch to Not sure and APRON will work out what this file is.",
    );
    expect(kindMismatchMessage(file("mail.eml"), "quote")).toBe(
      "An email goes in as Not sure, and APRON reads each attachment.",
    );
  });

  it("every chip has its formats and a one-line hint", () => {
    expect(uploadChoice("quote")).toMatchObject({ label: "Quote", formats: "PDF" });
    expect(uploadChoice("invoice").formats).toBe("PDF · CSV · XLSX");
    expect(uploadChoice(undefined).label).toBe("Not sure");
    expect(uploadChoice("po").hint).not.toBe("");
  });
});

describe("isRetryable", () => {
  it("restarts a failed or dead-stage document, never a held or finished one", () => {
    const dead = { pipeline: { extract: { status: "dead" } } };
    expect(isRetryable(doc({ status: "failed" }))).toBe(true);
    expect(isRetryable(doc({ status: "review", meta: dead }))).toBe(true);
    expect(isRetryable(doc({ status: "review" }))).toBe(false);
    expect(isRetryable(doc({ status: "quarantined", meta: dead }))).toBe(false);
    expect(isRetryable(doc({ status: "extracted", meta: dead }))).toBe(false);
  });
});

describe("documentGroup", () => {
  it("matches the API's groups", () => {
    expect(documentGroup(doc({ status: "received" }), undefined)).toBe("working");
    expect(documentGroup(doc({ status: "classified" }), undefined)).toBe("working");
    expect(documentGroup(doc({ status: "extracted" }), undefined)).toBe("done");
    expect(documentGroup(doc({ status: "review" }), undefined)).toBe("needs_you");
    expect(documentGroup(doc({ status: "quarantined" }), undefined)).toBe("held");
    expect(documentGroup(doc({ status: "failed" }), undefined)).toBe("failed");
    expect(documentGroup(csv(), undefined)).toBe("needs_you");
    expect(documentGroup(csv(), "done")).toBe("done");
    expect(documentGroup(csv(), "running")).toBe("working");
    expect(documentGroup(csv(), "failed")).toBe("failed");
    expect(documentGroup(doc({ kind: "email", mime: "message/rfc822" }), undefined)).toBe("done");
  });

  it("a dead stage fails an unfinished document but not one already in review", () => {
    const dead = { pipeline: { embed: stage("dead", 5, 9) } };
    expect(documentGroup(doc({ status: "classified", meta: dead }), undefined)).toBe("failed");
    expect(documentGroup(doc({ status: "review", meta: dead }), undefined)).toBe("needs_you");
  });

  it("only working documents or running stages keep the list polling fast", () => {
    expect(isInFlight(doc({ status: "parsed" }))).toBe(true);
    expect(isInFlight(csv())).toBe(false);
    expect(isInFlight(doc({ status: "review", meta: { pipeline: { extract: stage("running", 4) } } }))).toBe(true);
    expect(isInFlight(doc({ status: "extracted" }))).toBe(false);
  });
});

describe("documentSteps", () => {
  it("reads meta.pipeline in pipeline order whatever the JSONB key order", () => {
    const steps = documentSteps({
      document: doc({
        status: "classified",
        meta: {
          pipeline: {
            extract: stage("running", 7),
            classify: stage("completed", 5, 6),
            embed: stage("completed", 6, 7),
            parse: stage("completed", 1, 4),
          },
        },
      }),
      run: undefined,
      supplierName: undefined,
    });
    expect(steps.map((step) => [step.label, step.state])).toEqual([
      ["Received", "done"],
      ["Read text", "done"],
      ["Identified as Quote", "done"],
      ["Reading prices", "current"],
      ["Compare", "todo"],
    ]);
    expect(steps[1]).toMatchObject({ startedAt: at(1), finishedAt: at(4) });
    // Reading spans the page prep and the extraction, from the first start.
    expect(steps[3]).toMatchObject({ startedAt: at(6), finishedAt: null });
  });

  it("a type the buyer chose skips identification", () => {
    const steps = documentSteps({
      document: doc({
        kind: "contract",
        meta: {
          kind_source: "user",
          classification: { kind: "invoice", disagrees_with_user: true, confidence: 0.97 },
          pipeline: { parse: stage("completed", 1, 2), classify: stage("completed", 2, 3) },
        },
      }),
      run: undefined,
      supplierName: undefined,
    });
    expect(steps[2]).toMatchObject({ label: "Identify skipped", detail: "you chose Contract", state: "skipped" });
    expect(steps.at(-1)).toMatchObject({ label: "Read clauses", state: "todo" });
  });

  it("an email shows its sender check and who it belongs to", () => {
    const steps = documentSteps({
      document: doc({
        kind: "email",
        mime: "message/rfc822",
        source: "email",
        supplier_id: "s1",
        meta: {
          original_from: { display_name: "Crestline", address: "pricing@crestline.example" },
          pipeline: { parse: stage("completed", 1, 2), sender_check: stage("completed", 2, 3) },
        },
      }),
      run: undefined,
      supplierName: "Crestline Distribution",
    });
    expect(steps.map((step) => step.label)).toEqual(["Received", "Read email", "Sender checked", "Identify"]);
    expect(steps[2]?.detail).toBe("crestline.example belongs to Crestline Distribution");
  });

  it("a spreadsheet waits on mapping, then shows its import", () => {
    const waiting = documentSteps({ document: csv(), run: undefined, supplierName: undefined });
    expect(waiting.slice(-2).map((step) => [step.label, step.state])).toEqual([
      ["Map columns", "need"],
      ["Import rows", "todo"],
    ]);
    const imported = documentSteps({ document: csv(), run: run("done"), supplierName: undefined });
    expect(imported.slice(-2).map((step) => [step.label, step.state])).toEqual([
      ["Columns mapped", "done"],
      ["Imported rows", "done"],
    ]);
  });

  it("a held email marks the sender step failed", () => {
    const steps = documentSteps({
      document: doc({
        kind: "email",
        mime: "message/rfc822",
        status: "quarantined",
        meta: {
          status_reason: "display_name_claims_known_supplier, lookalike_domain",
          pipeline: { parse: stage("completed", 1, 2), sender_check: stage("completed", 2, 3) },
        },
      }),
      run: undefined,
      supplierName: undefined,
    });
    expect(steps[2]).toMatchObject({ label: "Sender held", state: "failed" });
  });
});

describe("rowStatus", () => {
  const reading = doc({
    meta: {
      pipeline: {
        parse: stage("completed", 1, 2),
        classify: stage("completed", 2, 3),
        embed: stage("running", 4),
      },
    },
  });

  it("a running step reads as its label and elapsed time, with a step track", () => {
    const status = rowStatus({ document: reading, run: undefined, supplierName: "Crestline", now: T0 + 45_000 });
    expect(status).toMatchObject({
      tone: "work",
      text: "Reading prices · 41 s",
      detail: "Quote · Crestline",
      action: null,
    });
    expect(status.track).toEqual(["done", "done", "done", "current", "todo"]);
  });

  it("a step past two minutes says so in neutral words", () => {
    const status = rowStatus({ document: reading, run: undefined, supplierName: undefined, now: T0 + 4_000 + 125_000 });
    expect(status).toMatchObject({ tone: "work", text: "Reading prices · 2:05", detail: "longer than usual" });
  });

  it("a document waiting for its first stage is queued", () => {
    expect(
      rowStatus({ document: doc({ status: "received" }), run: undefined, supplierName: undefined, now: T0 }),
    ).toMatchObject({
      tone: "idle",
      text: "Queued",
    });
  });

  it("rows that need a person carry their action", () => {
    expect(rowStatus({ document: csv(), run: undefined, supplierName: "Apex", now: T0 })).toMatchObject({
      tone: "need",
      text: "Map columns",
      detail: "Purchase order · Apex",
      action: "map",
    });
    expect(
      rowStatus({
        document: doc({ status: "quarantined", meta: { status_reason: "lookalike_domain" } }),
        run: undefined,
        supplierName: undefined,
        now: T0,
      }),
    ).toMatchObject({ tone: "bad", text: "Held for safety", action: "review" });
    expect(
      rowStatus({
        document: doc({ status: "review", meta: { status_reason: "supplier_unresolved" } }),
        run: undefined,
        supplierName: undefined,
        now: T0,
      }),
    ).toMatchObject({ tone: "need", text: "Supplier unknown", action: "review" });
  });

  it("done rows say what they produced", () => {
    const lines = { extraction: { lines: [{}, {}, {}, {}, {}, {}] } };
    expect(
      rowStatus({
        document: doc({ status: "extracted", meta: lines }),
        run: undefined,
        supplierName: undefined,
        now: T0,
      }),
    ).toMatchObject({
      tone: "ok",
      text: "6 price lines",
    });
    expect(rowStatus({ document: csv(), run: run("done"), supplierName: undefined, now: T0 })).toMatchObject({
      tone: "ok",
      text: "1,240 rows imported",
    });
    expect(rowStatus({ document: csv(), run: run("running"), supplierName: undefined, now: T0 })).toMatchObject({
      tone: "work",
      text: "Importing rows",
    });
  });
});

describe("documentReason", () => {
  it("turns sender codes into a sentence from the facts on the document", () => {
    const reason = documentReason(
      doc({
        status: "quarantined",
        meta: {
          status_reason: "unauthenticated_headers, display_name_claims_known_supplier, lookalike_domain",
          original_from: { display_name: "Meridian Supplies", address: "billing@meridian-supplies.example" },
        },
      }),
    );
    expect(reason?.text).toBe(
      "Claims to be Meridian Supplies, sent from meridian-supplies.example, which is not their domain. The sender could not be verified.",
    );
  });

  it("an attachment of a held email has no sender facts and still reads plainly", () => {
    expect(documentReason(doc({ status: "quarantined", meta: { status_reason: "lookalike_domain" } }))?.text).toBe(
      "Sent from a domain that looks like a known supplier's.",
    );
  });

  it("maps review codes with details and dead stages to words", () => {
    const text = (status_reason: string): string | undefined =>
      documentReason(doc({ status: "review", meta: { status_reason } }))?.text;
    expect(text("no_text_layer")).toBe(
      "This PDF has no text layer, likely a scan. Upload a text PDF or the original email.",
    );
    expect(text("extraction_checks: qty_not_in_source, price_not_in_source")).toBe(
      "Some lines did not match the file's text, so nothing was saved.",
    );
    expect(text("contract_page_reconstruction_failed:boom")).toBe("The contract pages could not be put back together.");
    expect(text("stage_dead:extract")).toBe("Reading the contents failed after several tries.");
    expect(text("something_new")).toBe("APRON stopped and needs a person to look at this file.");
    expect(documentReason(doc({ status: "failed", meta: { error: "PdfSyntaxError" } }))?.title).toBe("Couldn't read");
    expect(documentReason(doc({ status: "extracted" }))).toBeNull();
  });
});

describe("typeSource", () => {
  it("says whether the buyer chose the type or APRON found it", () => {
    expect(typeSource(doc({ meta: { kind_source: "user" } }))).toEqual({ how: "you chose", note: null });
    expect(
      typeSource(
        doc({ meta: { kind_source: "user", classification: { kind: "invoice", disagrees_with_user: true } } }),
      ),
    ).toEqual({ how: "you chose", note: "The file reads more like an invoice. Your choice stands." });
    expect(typeSource(doc({ meta: { classification: { confidence: 0.96 } } }))).toEqual({
      how: "detected from the file",
      note: null,
    });
    expect(typeSource(doc({ kind: "unknown" }))).toEqual({ how: null, note: null });
  });
});

describe("reviewSearch", () => {
  it("links the open review item for the document or its parent email", () => {
    const items = [{ id: "r9", subject_type: "document", subject_id: "parent" }];
    expect(reviewSearch(doc({ parent_document_id: "parent" }), items)).toEqual({ id: "r9" });
    expect(reviewSearch(doc(), items)).toEqual({});
  });
});
