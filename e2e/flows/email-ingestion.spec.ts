import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique, type Api } from "../helpers/api";
import { env } from "../helpers/env";

// Flow: inbound email through the HMAC-signed ingest endpoint (issues 069 to 075). Tenant identity comes
// only from the recipient's ingest key; the sender is checked against the seeded supplier contacts.
type Doc = {
  id: string;
  status: string;
  kind: string;
  source: string;
  supplier_id: string | null;
  message_id: string | null;
  parent_document_id: string | null;
  meta: Record<string, unknown>;
};
type DocDetail = Doc & { children: Doc[] };
type Ingested = { document_id: string; duplicate: boolean };

const fixture = (name: string) => new URL(`./fixtures/${name}`, import.meta.url).pathname;

// Reads an .eml template and fills its {{KEY}} placeholders, so every run posts a fresh Message-ID.
async function mail(name: string, vars: Record<string, string>): Promise<Buffer> {
  let text = await readFile(fixture(name), "utf8");
  for (const [key, value] of Object.entries(vars)) text = text.replaceAll(`{{${key}}}`, value);
  return Buffer.from(text);
}

async function emailDocs(api: Api, messageId: string): Promise<Doc[]> {
  const page = await api.json<{ items: Doc[] }>("GET", "/documents?source=email&limit=200");
  return page.items.filter((d) => d.message_id?.includes(messageId));
}

test.describe("email-ingestion", () => {
  test("forwarded Outlook email lands with the original supplier sender", async ({ buyer, buyerApi }) => {
    const id = unique("fwd");
    const res = await ingestEmail(await mail("email-fwd-outlook-meridian.eml", { MESSAGE_ID: id }));
    expect(res.status).toBe(201);
    const { document_id, duplicate } = (await res.json()) as Ingested;
    expect(duplicate).toBe(false);
    await buyerApi.runJobs();

    // Server: the embedded message's From wins over the forwarder's, and the sender verifies against Meridian.
    const doc = await buyerApi.json<DocDetail>("GET", `/documents/${document_id}`);
    const suppliers = await buyerApi.json<{ items: Array<{ id: string; name: string }> }>("GET", "/suppliers");
    const meridian = suppliers.items.find((s) => s.name === "Meridian Supplies");
    expect(doc.source).toBe("email");
    expect(doc.meta.forward_kind).toBe("attached");
    expect(doc.meta.headers_authenticated).toBe(true);
    expect(doc.meta.original_from).toEqual({ display_name: "Meridian Supplies", address: "quotes@meridiansupplies.example" });
    expect(doc.meta.forwarded_by).toEqual({ display_name: "Priya Buyer", address: "priya@harborfresh.example.com" });
    expect(doc.supplier_id).toBe(meridian?.id);
    expect(doc.status).not.toBe("quarantined");

    // Client: the documents screen attributes the forwarded mail to Meridian, not to the buyer who forwarded it.
    await buyer.goto("/documents?source=email");
    const row = buyer.getByTestId("document-row").filter({ hasText: id });
    await expect(row).toHaveCount(1);
    await expect(row).toHaveAttribute("data-document-id", document_id);
    await expect(row).toContainText("Email");
    await expect(row).toContainText("Meridian Supplies");
    await expect(row).not.toContainText("Held for safety");
  });

  test("duplicate message id is accepted as a no-op", async ({ buyer, buyerApi }) => {
    const id = unique("dup");
    const raw = await mail("email-fwd-outlook-meridian.eml", { MESSAGE_ID: id });
    const first = await ingestEmail(raw);
    const second = await ingestEmail(raw);
    expect([first.status, second.status]).toEqual([201, 200]);
    const a = (await first.json()) as Ingested;
    const b = (await second.json()) as Ingested;
    expect(a.duplicate).toBe(false);
    expect(b).toEqual({ document_id: a.document_id, duplicate: true });
    await buyerApi.runJobs();

    // Server and client: exactly one document for the Message-ID.
    const docs = await emailDocs(buyerApi, id);
    expect(docs.map((d) => d.id)).toEqual([a.document_id]);
    await buyer.goto("/documents?source=email");
    await expect(buyer.getByTestId("document-row").filter({ hasText: id })).toHaveCount(1);
  });

  test("lookalike sender is quarantined and never extracted", async ({ buyer, buyerApi }) => {
    const id = unique("lookalike");
    // A real quote PDF, made unique per run by a trailing PDF comment so its sha256 never collides.
    const pdf = Buffer.concat([await readFile(fixture("quote_meridian.pdf")), Buffer.from(`\n%${id}\n`)]);
    const pdfBase64 = pdf.toString("base64").match(/.{1,76}/g)?.join("\n") ?? "";
    const res = await ingestEmail(await mail("email-lookalike-meridian.eml", { MESSAGE_ID: id, PDF_BASE64: pdfBase64 }));
    expect(res.status).toBe(201);
    const { document_id } = (await res.json()) as Ingested;
    await buyerApi.runJobs();

    // Server: the email and its attachment are quarantined, and no stage past the sender check ever started.
    const doc = await buyerApi.json<DocDetail>("GET", `/documents/${document_id}`);
    expect(doc.status).toBe("quarantined");
    expect(doc.supplier_id).toBeNull();
    expect(doc.meta.original_from).toEqual({ display_name: "Meridian Supplies", address: "billing@meridian-supplies.example" });
    expect(doc.children).toHaveLength(1);
    const child = doc.children[0]!;
    expect(child.status).toBe("quarantined");
    expect(child.kind).toBe("unknown");
    for (const d of [doc, child]) {
      // A stage may have been queued before the quarantine landed; none may have started.
      const { pipeline } = await buyerApi.json<{ pipeline: Record<string, { status: string }> }>("GET", `/documents/${d.id}/pipeline`);
      for (const stage of ["classify", "embed", "extract"]) expect(["running", "completed"], `${d.id} ${stage}`).not.toContain(pipeline[stage]?.status);
    }

    // Server: one open sender_mismatch review item for this email, naming the lookalike reasons.
    const items = await buyerApi.json<Array<{ kind: string; status: string; subject_id: string; reason: string | null }>>(
      "GET",
      "/review?kind=sender_mismatch&subject_type=document",
    );
    const mine = items.filter((i) => i.subject_id === document_id);
    expect(mine).toHaveLength(1);
    expect(mine[0]!.status).toBe("open");
    expect(mine[0]!.reason).toContain("lookalike_domain");

    // Client: the quarantined filter shows the email, and the review queue lists it as a sender mismatch.
    await buyer.goto("/documents?status=quarantined");
    const row = buyer.getByTestId("document-row").filter({ hasText: id });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText("Held for safety");
    // Unmatched: the row names no supplier and the detail pane says so.
    await row.getByRole("button").first().click();
    await expect(buyer.getByText("Not matched yet")).toBeVisible();
    // Check opens its sender-mismatch question and says why in words, not the lookalike_domain code.
    const open = await buyerApi.json<Array<{ id: string; subject_id: string; kind: string }>>("GET", "/review?status=open");
    const mismatch = open.find((item) => item.subject_id === document_id && item.kind === "sender_mismatch");
    if (mismatch === undefined) throw new Error("The lookalike email has no sender_mismatch review item");
    await buyer.goto(`/review?id=${mismatch.id}`);
    await expect(buyer.getByTestId("review-detail")).toContainText(/domain looks like one of your suppliers/);
  });

  test("bad HMAC is a 401 problem details", async ({ buyerApi }) => {
    const id = unique("badsig");
    const raw = await mail("email-fwd-outlook-meridian.eml", { MESSAGE_ID: id });
    const form = new FormData();
    form.set("recipient", env.ingestAddress);
    form.set("raw", new Blob([new Uint8Array(raw)], { type: "message/rfc822" }), "message.eml");
    const res = await fetch(`${env.apiUrl}/ingest/email`, {
      method: "POST",
      headers: { "x-ingest-signature": `sha256=${"0".repeat(64)}` },
      body: form,
    });
    expect(res.status).toBe(401);
    expect(res.headers.get("content-type")).toContain("application/problem+json");
    expect(await res.json()).toMatchObject({ type: "invalid_signature", title: "Invalid signature", status: 401 });

    // Product: nothing was stored for the rejected message.
    expect(await emailDocs(buyerApi, id)).toEqual([]);
  });

  test("supplier email shows the forwarding address first, then each way mail arrives", async ({ admin, adminApi }) => {
    // Mailbox sync (Nylas) is off on the local stack: GET /mailboxes lists (none in the seed) and says so (#797),
    // so the page shows sync off before anyone clicks Connect.
    const mailboxes = await adminApi.json<{ sync_enabled: boolean; items: unknown[] }>("GET", "/mailboxes");
    expect(mailboxes.sync_enabled).toBe(false);
    const settings = await adminApi.json<{ ingest_address: string }>("GET", "/settings");
    const stats = await adminApi.json<{ manual_forward_count_this_month: number }>("GET", "/ingest/stats");
    // Server: the address shown is the one the ingest endpoint resolves; the seed alone has email documents.
    expect(settings.ingest_address).toBe(env.ingestAddress);
    const forwarded = stats.manual_forward_count_this_month;
    expect(forwarded).toBeGreaterThan(0);

    await admin.goto("/setup/email");
    await expect(admin.getByTestId("ingest-address")).toContainText(env.ingestAddress);
    await expect(admin.getByText("Mailbox sync is off in this deployment. Forwarding still works.")).toBeVisible();
    const google = admin.getByRole("row", { name: /Google mailbox/ });
    await expect(google).toContainText("Off here");
    await expect(google.getByRole("button", { name: "Connect" })).toHaveCount(0);
    const forward = admin.getByRole("row", { name: /You forward it/ });
    await expect(forward).toContainText("In use");
    await expect(forward).toContainText(`${forwarded.toString()} ${forwarded === 1 ? "email" : "emails"} this month`);

    await admin.goto("/setup/mailboxes");
    await expect(admin.getByText("Mailbox sync is off in this deployment.")).toBeVisible();
    await expect(admin.getByRole("button", { name: /connect a google mailbox/i })).toHaveCount(0);
  });

  test("a buyer sees the forwarding address and no admin-only connect", async ({ buyer, buyerApi }) => {
    // Server: any member reads the address; /settings stays admin-only.
    const address = await buyerApi.json<{ ingest_address: string }>("GET", "/ingest/address");
    expect(address.ingest_address).toBe(env.ingestAddress);

    await buyer.goto("/setup/email");
    await expect(buyer.getByTestId("ingest-address")).toContainText(env.ingestAddress);
    await expect(buyer.getByRole("button", { name: /^connect$/i })).toHaveCount(0);

    await buyer.goto("/setup/mailboxes");
    await expect(buyer.getByText("Only an admin can connect a mailbox or change its folder.")).toBeVisible();
    await expect(buyer.getByRole("button", { name: /connect a google mailbox/i })).toHaveCount(0);

    // The documents inbox shows the same forwarding address in its header.
    await buyer.goto("/documents");
    await expect(buyer.getByTestId("documents-ingest-address")).toContainText(env.ingestAddress);
  });
});
