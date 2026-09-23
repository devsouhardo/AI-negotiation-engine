import { readFile } from "node:fs/promises";
import path from "node:path";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";
import { DocumentsPage } from "./pages/documents";
import { MappingPage } from "./pages/mapping";
import { ReviewPage } from "./pages/review";
import { ComparePage } from "./pages/compare";
import { OpportunitiesPage } from "./pages/opportunities";
import { NegotiationPage } from "./pages/negotiation";
import { ApprovalsPage } from "./pages/approvals";
import { SavingsPage } from "./pages/savings";

// The whole product on the seeded stack, asserting verified deterministic outputs and documenting
// known gaps from the product mock (issue 291): import a CSV, upload a quote, resolve a pack,
// compare, see the opportunity, negotiate, get blocked by the firewall, fix, submit, approve,
// send, receive a counter, accept, close, and see savings move from agreed to realized when an
// invoice arrives.
//
// The seed's one negotiable opportunity (the Meridian gloves cheaper-quote) can only ever start
// one negotiation -- POST /opportunities/{id}/negotiate refuses once its status leaves "open",
// and nothing ever moves it back. So "blocked draft cannot be submitted" runs first and creates
// that one negotiation; "full journey" picks up the same negotiation by its stored URL instead
// of starting a second one, for its own remove-claim-and-submit-for-real step onward. Serial mode
// makes that order dependency explicit instead of relying on file declaration order alone.
const FIXTURES = path.resolve(import.meta.dirname, "fixtures");

test.describe.configure({ mode: "serial" });

test.describe("full journey", () => {
  let negotiationUrl = "";

  test("blocked draft cannot be submitted", async ({ buyer, buyerApi }) => {
    const opportunities = new OpportunitiesPage(buyer);
    const negotiation = new NegotiationPage(buyer);

    await opportunities.goto();
    await opportunities.open(/Meridian/i);
    await opportunities.startNegotiation();
    negotiationUrl = buyer.url();
    const negotiationId = negotiationUrl.split("/negotiations/")[1];
    if (negotiationId === undefined) throw new Error("No negotiation id in the URL");

    await negotiation.setTarget("0.455", "0.475");
    await expect(negotiation.state()).toHaveText("TARGET_SET");
    await negotiation.draftAsk();
    await expect(negotiation.state()).toHaveText("ASK_DRAFTED");
    await negotiation.injectFabricatedNumber();

    await expect(negotiation.claimBlocked().first()).toBeVisible();
    await expect(negotiation.submitButton()).toBeDisabled();

    // The disabled button cannot be clicked into a request; prove the server enforces
    // the same block directly, exactly as a bypassed or replayed client would hit it.
    // Node-side, like every other deliberate-error case (helpers/api.ts's expectProblem):
    // the browser's own devtools log a console error for any 4xx response a page's own
    // fetch sees, which the network watcher always treats as a failure with no way to
    // allow it away, so a genuinely-expected error status is proven off the page.
    await buyerApi.expectProblem("POST", `/negotiations/${negotiationId}/submit`, 409);

    // Left blocked and undrafted-over on purpose: the next test removes the claim and
    // continues this exact negotiation instead of starting a second one.
  });

  test("full journey from import to realized savings", async ({ buyer, admin, buyerApi, adminApi }) => {
    const documents = new DocumentsPage(buyer);
    const adminDocuments = new DocumentsPage(admin);
    const adminMapping = new MappingPage(admin);
    const review = new ReviewPage(buyer);
    const compare = new ComparePage(buyer);
    const opportunities = new OpportunitiesPage(buyer);
    const negotiation = new NegotiationPage(buyer);
    const approvals = new ApprovalsPage(admin);
    const savings = new SavingsPage(buyer);

    await test.step("import the NetSuite export: 1,240 rows, 3 rejected", async () => {
      // Creating a new import mapping is an admin-only action (POST /import-mappings
      // requires require_role("admin")); the buyer only ever reuses a saved one.
      await adminDocuments.goto();
      const csvId = await adminDocuments.upload(path.join(FIXTURES, "netsuite_po_export.csv"));
      await adminDocuments.waitForMapRedirect();
      await adminMapping.mapColumn("po_number", "PO Number");
      await adminMapping.mapColumn("ordered_at", "Order Date");
      await adminMapping.mapColumn("supplier_name", "Vendor");
      await adminMapping.mapColumn("description", "Description");
      await adminMapping.mapColumn("quantity", "Qty");
      await adminMapping.mapColumn("unit_price", "Rate");
      await adminMapping.mapColumn("currency", "Currency");
      await adminMapping.chooseTaxConvention("exclusive");
      await adminMapping.setMappingName(unique("po-import"));
      await adminMapping.startImport();
      await adminApi.runJobs();

      // The document row is asserted client-side; the exact counts come from the API record
      // for this document's own import run, since a filename can collide with an earlier
      // local run's document with the same content (server dedupes uploads by sha256).
      await documents.goto();
      await expect(documents.rowById(csvId).first()).toBeVisible();
      const runs = await adminApi.json<
        Array<{ document_id: string; rows_total: number; rejected: number }>
      >("GET", `/imports?document_id=${csvId}`);
      const run = runs.at(-1);
      if (run === undefined) throw new Error("No import run was recorded for the CSV upload");
      expect(run.rows_total).toBe(1243);
      expect(run.rejected).toBe(3);
    });

    await test.step("upload the Meridian quote and see it parsed", async () => {
      await documents.goto();
      const quoteId = await documents.upload(path.join(FIXTURES, "quote_meridian.pdf"));
      await buyerApi.runJobs();
      await documents.goto();
      await expect(documents.rowById(quoteId).first()).toContainText(/parsed/i);
      const uploaded = await buyerApi.json<{ status: string }>("GET", `/documents/${quoteId}`);
      expect(uploaded.status).toBe("parsed");
    });

    await test.step("resolve the pallet pack in review", async () => {
      await review.goto();
      await review.resolvePack(/pallet|case/i, "10");
      await buyerApi.runJobs();
    });

    await test.step("comparison shows Apex 0.480, Meridian 0.488, Crestline 0.470 after the pack resolves, Delta blocked", async () => {
      const rfqs = await buyerApi.json<{ items: Array<{ id: string; title: string }> }>("GET", "/rfqs");
      const rfq = rfqs.items.find((candidate) => candidate.title.startsWith("RFQ-2031"));
      if (rfq === undefined) throw new Error("Seed RFQ-2031 was not found");

      await compare.gotoRfq(rfq.id);
      await expect(compare.row(/Apex/)).toContainText("0.480");
      await expect(compare.row(/Meridian/)).toContainText("0.488");
      await expect(compare.row(/Delta/)).toContainText(/blocked|tier_incompatible/i);

      // The pack may already have confirmed as unresolved via the review queue above; the
      // comparison screen's own checkbox is the second, independently sufficient path to the
      // same fact (compare.spec.ts's own proven pattern) when review had nothing left to do.
      await compare.confirmPack(/ItemPack: 1 case = 10 boxes = 1,000 each/);
      await buyerApi.runJobs();
      await compare.gotoRfq(rfq.id);
      await expect(compare.row(/Crestline/)).toContainText("0.470");
    });

    await test.step("opportunities: the gloves row shows a verified number", async () => {
      await opportunities.goto("all");
      await expect(opportunities.row(/Meridian/i)).toContainText(/verified|probable/i);
      await expect(opportunities.row(/Meridian/i)).toContainText(/[1-9][\d,]*/);
    });

    await test.step("pick up the blocked negotiation, fix the draft, submit", async () => {
      await buyer.goto(negotiationUrl);
      await expect(negotiation.claimBlocked().first()).toBeVisible();
      await expect(negotiation.submitButton()).toBeDisabled();
      await negotiation.removeUnsourcedClaim();
      await expect(negotiation.claimBlocked()).toHaveCount(0);

      await negotiation.submitForApproval();
      await expect(negotiation.state()).toHaveText("WAITING_APPROVAL");
    });

    await test.step("admin approves from the approvals queue, buyer sends", async () => {
      const pending = await adminApi.json<
        Array<{ id: string; status: string; subject_summary: string | null }>
      >("GET", "/approvals");
      const approval = pending.find(
        (candidate) =>
          candidate.status === "pending" &&
          candidate.subject_summary !== null &&
          /meridian/i.test(candidate.subject_summary) &&
          candidate.subject_summary.includes("0.455"),
      );
      if (approval === undefined) throw new Error("Pending approval for the 0.455 Meridian ask was not found");

      await approvals.goto();
      await approvals.approve(approval.id);

      await buyer.goto(negotiationUrl);
      await negotiation.copyMailto();
      await negotiation.markSent();
      await expect(negotiation.state()).toHaveText("SENT");
    });

    await test.step("supplier counters at 0.468 DAP, reassess, accept, close to agreed", async () => {
      const raw = (await readFile(path.join(FIXTURES, "reply_counter_0468.eml"))).toString("utf8");
      const res = await ingestEmail(Buffer.from(raw.replace("{{MESSAGE_ID}}", unique("journey-reply"))));
      expect(res.status).toBe(201);
      await buyerApi.runJobs();

      await expect(async () => {
        await buyer.reload();
        await expect(negotiation.state()).toHaveText("COUNTER");
      }).toPass({ timeout: 30_000, intervals: [2_000] });

      await negotiation.reassess();
      await negotiation.acceptCounter();
      await expect(negotiation.state()).toHaveText("ACCEPT");
      await negotiation.closeAndRecord();
      await expect(negotiation.state()).toHaveText("CLOSED");

      // The fresh seeded journey deterministically agrees 200: classify_reply lands the 0.468
      // DAP counter at 0.420, while annual volume currently comes only from genuine linked
      // invoice observations (2,000 in the baseline import), not the seed declaration. #467
      // tracks the separate seed/data-contract design needed to use the intended 120,000 volume.
      await savings.goto();
      await expect(savings.row(/Meridian/i)).toContainText("200");
      await expect(savings.row(/Meridian/i)).toContainText("Agreed");
    });

    await test.step("an invoice at the agreed landed price realizes the saving", async () => {
      // The PDF invoice pipeline has no extraction stage yet (signals/document-classify-extract-stage-missing.md):
      // a raw PDF upload never becomes a PriceObservation. Realization is proven the same way the
      // NetSuite import above is: a mapped invoice import, which does run the real normalize ->
      // realize_savings path end to end.
      //
      // Invoiced at 0.420, not the supplier's nominal 0.468 DAP counter: realization.apply
      // (apps/api/app/services/realization.py) only realizes within 0.5% of the savings event's
      // own agreed_price, which is 0.420 -- the same landed figure classify_reply computed for
      // the agreed step above (see the comment there and
      // signals/counter-reply-normalization-ignores-its-own-incoterm.md). An invoice for the raw
      // 0.468 is >0.5% off 0.420 and would route to review instead of realizing; this fixture
      // invoices at the price the system actually agreed to, exercising the real match/apply path.
      await adminDocuments.goto();
      await adminDocuments.upload(path.join(FIXTURES, "invoice_meridian_0420.csv"));
      await adminDocuments.waitForMapRedirect();
      await admin.getByLabel("Template").selectOption("invoice");
      await adminMapping.mapColumn("invoice_number", "Invoice Number");
      await adminMapping.mapColumn("issued_at", "Invoice Date");
      await adminMapping.mapColumn("supplier_name", "Vendor");
      await adminMapping.mapColumn("description", "Description");
      await adminMapping.mapColumn("quantity", "Qty");
      await adminMapping.mapColumn("unit_price", "Rate");
      await adminMapping.mapColumn("currency", "Currency");
      await adminMapping.chooseTaxConvention("exclusive");
      await adminMapping.setMappingName(unique("invoice-import"));
      await adminMapping.startImport();
      await adminApi.runJobs();

      await savings.goto();
      await expect(savings.row(/Meridian/i)).toContainText(/realized/i);
    });
  });
});
