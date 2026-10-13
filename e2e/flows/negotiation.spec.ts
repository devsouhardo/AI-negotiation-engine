import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { freshSeed, ingestEmail, unique, type Api, type Problem } from "../helpers/api";
import path from "node:path";
import { NegotiationPage } from "./pages/negotiation";

// Flow: the state machine end to end (#261). The first test walks the seed's one negotiable
// opportunity (the Meridian gloves quote) to closed. Every other test needs a negotiation of its
// own, so it records a new supplier quote through the real quotes API: the normalize and scan jobs
// that quote queues turn it into a fresh verified cheaper-quote opportunity, exactly as a quote
// arriving in production would. Only the gloves and the sanitizer have a seeded baseline to beat.
// Each test quotes a different supplier and item pair, because a newer quote from the same supplier
// for the same item replaces that supplier's open opportunity.
//
// Model calls replay recorded cassettes (apps/api/tests/golden/cassettes). A draft replays only when
// its rendered request matches a recording apart from evidence ids, so a test that drafts repeats the
// seed's Meridian gloves line exactly (GLOVES_LINE): with the 0.455 target, its ask is the recorded
// one test 1 gets, whichever supplier it goes to.

type Opportunity = {
  id: string;
  status: string;
  confidence: string;
  supplier: { id: string; name: string };
  item: { id: string; name: string };
};
type Evidence = { evidence_id: string; role: string };
type FirewallClaim = { text: string; status: string; reason: string | null; evidence_id: string | null };
type Message = {
  id: string;
  direction: string;
  status: string;
  firewall_result: { ok: boolean; claims?: FirewallClaim[] } | null;
};
type Approval = {
  id: string;
  status: string;
  risk_tier: string;
  why_this_tier: string[];
  allowed_actions: string[];
};
type Negotiation = {
  id: string;
  state: string;
  target_price: string | null;
  closed_outcome: string | null;
  messages: Message[];
  approvals: Approval[];
};
type ReviewItem = { id: string; kind: string; subject_id: string; status: string; reason: string };
type SavingsEvent = { id: string; status: string; supplier_name: string; item_name: string };

const GLOVES = "Nitrile gloves, medium";
const SANITIZER = "Hand sanitizer 5L";

type QuoteLine = {
  quoted_price: string;
  quoted_unit: string;
  quantity: string;
  min_quantity: string;
  tax_included: boolean;
  tax_rate: string;
  freight_amount: string;
  incoterm: string;
};

// The seed's Meridian gloves line (SQ-2031-B): 0.55 each, 20% tax included, 30 freight, EXW,
// landed at 0.488333 against Apex's 0.52 baseline.
const GLOVES_LINE: QuoteLine = {
  quoted_price: "0.55",
  quoted_unit: "each",
  quantity: "1000",
  min_quantity: "1000",
  tax_included: true,
  tax_rate: "0.2",
  freight_amount: "30",
  incoterm: "EXW",
};

// A tax-exclusive, freight-free DAP line for one unit, landed at its quoted price.
function plainLine(quotedPrice: string, quotedUnit: string): QuoteLine {
  return {
    quoted_price: quotedPrice,
    quoted_unit: quotedUnit,
    quantity: "1",
    min_quantity: "1",
    tax_included: false,
    tax_rate: "0",
    freight_amount: "0",
    incoterm: "DAP",
  };
}

// Records a one-line USD quote from a seeded supplier for a seeded item through the real quotes
// API, drains the jobs it queues, and returns the open opportunity the scan found for it.
async function quoteOpportunity(api: Api, supplierName: string, itemName: string, line: QuoteLine): Promise<Opportunity> {
  const suppliers = await api.json<{ items: Array<{ id: string; name: string }> }>("GET", "/suppliers");
  const supplier = suppliers.items.find((candidate) => candidate.name === supplierName);
  if (supplier === undefined) throw new Error(`Seeded supplier ${supplierName} was not found`);
  const items = await api.json<{ items: Array<{ id: string; name: string }> }>("GET", "/items");
  const item = items.items.find((candidate) => candidate.name === itemName);
  if (item === undefined) throw new Error(`Seeded item ${itemName} was not found`);

  await api.json("POST", "/quotes", {
    supplier_id: supplier.id,
    reference: unique("neg-quote"),
    quoted_at: new Date().toISOString().slice(0, 10),
    currency: "USD",
    lines: [
      {
        line_no: 1,
        line_type: "goods",
        supplier_description: itemName,
        canonical_item_id: item.id,
        currency: "USD",
        payment_terms: "Net 30",
        ...line,
      },
    ],
  });
  await api.runJobs();

  const opportunities = await api.json<{ items: Opportunity[] }>("GET", "/opportunities?status=open&limit=200");
  const opportunity = opportunities.items.find(
    (candidate) => candidate.supplier.id === supplier.id && candidate.item.id === item.id,
  );
  if (opportunity === undefined) throw new Error(`No open opportunity was found for the ${supplierName} ${itemName} quote`);
  expect(opportunity.confidence).toBe("verified");
  return opportunity;
}

// Starts the negotiation from the opportunity's own row on /opportunities, as a buyer does, and
// returns the new negotiation's id.
async function startNegotiation(page: Page, opportunityId: string): Promise<string> {
  await page.goto(`/opportunities?id=${opportunityId}`);
  await page.getByRole("button", { name: /start negotiation/i }).click();
  await page.waitForURL(/\/negotiations\/[0-9a-f-]+$/);
  const id = page.url().split("/negotiations/")[1];
  if (id === undefined) throw new Error("No negotiation id in the URL");
  await expect(new NegotiationPage(page).state()).toHaveText("INITIATED");
  return id;
}

function currentOut(negotiation: Negotiation): Message {
  const message = negotiation.messages.filter((candidate) => candidate.direction === "out").at(-1);
  if (message === undefined) throw new Error(`Negotiation ${negotiation.id} has no outbound message`);
  return message;
}

// Sets the same in-policy target test 1 uses and drafts the ask through the workspace.
async function targetAndDraft(page: Page): Promise<void> {
  const negotiation = new NegotiationPage(page);
  await negotiation.setTarget("0.455", "0.475");
  await expect(negotiation.state()).toHaveText("TARGET_SET");
  await negotiation.draftAsk();
  await expect(negotiation.state()).toHaveText("ASK_DRAFTED");
}

test.describe("negotiation", () => {
  test("walks NEG-0142 from target to closed on the seed", async ({ buyer, admin, buyerApi, allow }) => {
    // The mock's NEG-0142 is a UUID-keyed row on the real seed, not a literal
    // ID: it is the negotiation created from the seed's verified Meridian
    // gloves opportunity, walked the same way the product-mock demo does
    // ("target -> draft -> approve -> reply -> close -> invoice").
    let negotiationUrl = "";

    await test.step("start the negotiation from the seeded Meridian gloves opportunity", async () => {
      await buyer.goto("/opportunities");
      await buyer.getByRole("row", { name: /Meridian Supplies/i }).first().click();
      await buyer.getByRole("button", { name: /start negotiation/i }).click();
      await buyer.waitForURL(/\/negotiations\//);
      negotiationUrl = buyer.url();
      await expect(buyer.getByTestId("state-current")).toHaveText("INITIATED");
    });

    await test.step("set target and draft the ask", async () => {
      await buyer.getByLabel(/target price/i).fill("0.455");
      await buyer.getByLabel(/walk-away price/i).fill("0.475");
      await buyer.getByRole("button", { name: /^set target$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("TARGET_SET");
      await buyer.getByRole("button", { name: /^draft ask$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("ASK_DRAFTED");
    });

    await test.step("a fabricated number blocks submit until removed", async () => {
      await buyer.getByRole("button", { name: /fabricated number/i }).click();
      await expect(buyer.getByTestId("claim-blocked")).toBeVisible();
      await expect(buyer.getByRole("button", { name: /submit for approval/i })).toBeDisabled();
      await buyer.getByRole("button", { name: /remove unsourced claim/i }).click();
      await expect(buyer.getByTestId("claim-blocked")).toHaveCount(0);
    });

    await test.step("submit for approval", async () => {
      await buyer.getByRole("button", { name: /submit for approval/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("WAITING_APPROVAL");
    });

    await test.step("admin approves, buyer sends the mailto draft", async () => {
      await admin.goto(negotiationUrl);
      await admin.getByRole("button", { name: /^approve$/i }).click();
      await buyer.goto(negotiationUrl);
      await buyer.getByRole("button", { name: /^open in mail app$/i }).click();
      // The workspace runs one action at a time and ignores a click while another is in flight,
      // so wait for the send tool's mailto link before marking the draft sent.
      await expect(buyer.getByRole("link", { name: /^open in mail app$/i })).toBeVisible();
      await buyer.getByRole("button", { name: /^i sent it$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("SENT");
    });

    await test.step("supplier counters, buyer accepts the written counter, then closes", async () => {
      const raw = await readFile(
        path.resolve(import.meta.dirname, "..", "fixtures", "files", "reply_counter_0468.eml"),
      );
      const res = await ingestEmail(
        Buffer.from(raw.toString("utf8").replace("{{MESSAGE_ID}}", unique("reply"))),
      );
      expect(res.status).toBe(201);
      await expect(async () => {
        await buyer.reload();
        await expect(buyer.getByTestId("state-current")).toHaveText("COUNTER");
      }).toPass({ timeout: 60_000, intervals: [2_000] });
      // 0.468 against the 0.455 target: the API states the distance, the browser only shows it.
      await expect(buyer.getByText(/2\.9% above your target/)).toBeVisible();
      await buyer.getByRole("button", { name: /^accept 0\.468, needs approval$/i }).click();
      // Accepting waits on its own approval (#785): a buyer cannot decide the medium accept they asked for.
      await expect(new NegotiationPage(buyer).acceptPending()).toHaveText(/waits on an approver\.$/);
      await expect(buyer.getByTestId("state-current")).toHaveText("COUNTER");
      await admin.goto(negotiationUrl);
      await admin.getByRole("button", { name: /^approve$/i }).click();
      await expect(admin.getByTestId("state-current")).toHaveText("ACCEPT");
      await expect(admin.getByText(/^Agreed 0\.468\/unit from /)).toBeVisible();
      await buyer.reload();
      await expect(buyer.getByTestId("state-current")).toHaveText("ACCEPT");
      await buyer.getByRole("button", { name: /^close as won$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("CLOSED");
    });
  });

  test("target outside policy is rejected with the violation", async ({ buyer, buyerApi, allow }) => {
    const negotiation = new NegotiationPage(buyer);
    // Against Crestline's 3.10 per litre baseline for sanitizer.
    const opportunity = await quoteOpportunity(buyerApi, "Bluepeak Logistics", SANITIZER, plainLine("2.90", "L"));
    const id = await startNegotiation(buyer, opportunity.id);

    // 2.40 against the 2.90 landed reference asks for about 17% off; the seed policy allows 12%.
    // Deliberate: the workspace's own set-target call is refused with a 409 policy violation.
    allow(409, /\/negotiations\/[^/]+\/target$/);
    await negotiation.setTarget("2.40", "2.60");
    await expect(negotiation.alert()).toHaveText("Negotiation policy violation");
    await expect(negotiation.state()).toHaveText("INITIATED");

    const problem = (await buyerApi.expectProblem("POST", `/negotiations/${id}/target`, 409, {
      target_price: "2.40",
      walk_away_price: "2.60",
    })) as Problem & { extensions: { violations: unknown[] } };
    expect(problem.type).toBe("concession_exceeds_limit");
    expect(problem.detail).toBe("Requested concession exceeds the tenant's limit.");
    expect(problem.extensions.violations).toEqual([
      { code: "concession_exceeds_limit", detail: "Requested concession exceeds the tenant's limit.", limit: "12.00", actual: "17.24" },
    ]);

    const record = await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`);
    expect(record.state).toBe("INITIATED");
    expect(record.target_price).toBeNull();
  });

  test("fabricated claim blocks submit and creates a review item", async ({ buyer, buyerApi }) => {
    const negotiation = new NegotiationPage(buyer);
    const opportunity = await quoteOpportunity(buyerApi, "Delta Gloves GmbH", GLOVES, GLOVES_LINE);
    const id = await startNegotiation(buyer, opportunity.id);
    await targetAndDraft(buyer);
    await expect(negotiation.submitButton()).toBeEnabled();

    await negotiation.injectFabricatedNumber();
    await expect(negotiation.claimBlocked().filter({ hasText: "0.61" })).toBeVisible();
    await expect(negotiation.submitButton()).toBeDisabled();

    const message = currentOut(await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`));
    expect(message.status).toBe("blocked");
    expect(message.firewall_result?.ok).toBe(false);
    expect(message.firewall_result?.claims).toContainEqual(
      expect.objectContaining({ text: "0.61", status: "blocked", reason: "unclaimed number" }),
    );
    // The disabled button cannot send a request; the server refuses the same submit on its own.
    await buyerApi.expectProblem("POST", `/negotiations/${id}/submit`, 409);
    expect((await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`)).state).toBe("ASK_DRAFTED");

    const review = await buyerApi.json<ReviewItem[]>("GET", "/review?status=open&subject_type=negotiation_message");
    const item = review.find((candidate) => candidate.subject_id === message.id);
    if (item === undefined) throw new Error(`No open review item for blocked message ${message.id}`);
    expect(item.kind).toBe("firewall_blocked");
    expect(item.reason).toBe("unclaimed number");

    // Rows carry their full id in a test id; the queue shows no id text (#621).
    await buyer.goto(`/review?id=${item.id}`);
    const row = buyer.getByRole("region", { name: /Blocks a negotiation/i }).getByTestId(`review-row-${item.id}`);
    await expect(row).toHaveCount(1);
    await expect(buyer.getByTestId("review-detail")).toContainText(/unclaimed number/i);
  });

  test("do-not-cite off makes the Apex baseline claim allowed", async ({ buyer, admin, buyerApi, adminApi }) => {
    // Only a model-drafted claim is linked to its evidence, so the Apex baseline claim exists only
    // in a draft written while Apex may be cited; its draft_ask cassette is 01a0d2f4-42e3-....json.
    const negotiation = new NegotiationPage(buyer);
    // The switch lives on the supplier's record, opened beside the suppliers list.
    const apexToggle = admin.getByRole("switch", { name: "Do not cite Apex Packaging Co" });
    type Supplier = { id: string; name: string; do_not_cite: boolean };
    const apexRecord = async (): Promise<Supplier> => {
      const suppliers = await adminApi.json<{ items: Supplier[] }>("GET", "/suppliers");
      const apex = suppliers.items.find((candidate) => candidate.name === "Apex Packaging Co");
      if (apex === undefined) throw new Error("Seeded supplier Apex Packaging Co was not found");
      return apex;
    };
    // The toggle is controlled by the server's record: it flips once the PATCH returns and the
    // suppliers list refetches, so click and then wait for the new state.
    const setDoNotCite = async (value: boolean): Promise<void> => {
      await apexToggle.click();
      await expect(apexToggle).toBeChecked({ checked: value });
      expect((await apexRecord()).do_not_cite).toBe(value);
    };

    const opportunity = await quoteOpportunity(buyerApi, "Meridian Supplies", GLOVES, GLOVES_LINE);
    const detail = await buyerApi.json<{ evidence_chain: Evidence[] }>("GET", `/opportunities/${opportunity.id}`);
    const baseline = detail.evidence_chain.find((evidence) => evidence.role === "baseline");
    if (baseline === undefined) throw new Error("The opportunity has no baseline evidence");

    await admin.goto(`/suppliers/${(await apexRecord()).id}`);
    await expect(apexToggle).toBeChecked();
    await setDoNotCite(false);

    const id = await startNegotiation(buyer, opportunity.id);
    await targetAndDraft(buyer);
    const drafted = currentOut(await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`));
    const claim = drafted.firewall_result?.claims?.find((candidate) => candidate.evidence_id === baseline.evidence_id);
    if (claim === undefined) throw new Error("The drafted ask cites no Apex baseline claim");
    expect(claim.status).toBe("ok");
    await expect(negotiation.firewallRow(claim.text)).toContainText("verified");

    // Back on, the same claim is excluded and the ask cannot be submitted; off again, it is allowed.
    const recheck = (): Promise<Message> => buyerApi.json<Message>("POST", `/negotiations/${id}/draft/recheck`);
    await setDoNotCite(true);
    expect((await recheck()).firewall_result?.claims).toContainEqual(
      expect.objectContaining({ text: claim.text, status: "excluded", reason: "excluded_evidence" }),
    );
    await buyer.reload();
    await expect(negotiation.firewallRow(claim.text)).toContainText("excluded");
    await expect(negotiation.submitButton()).toBeDisabled();

    await setDoNotCite(false);
    const allowed = await recheck();
    expect(allowed.firewall_result?.ok).toBe(true);
    expect(allowed.firewall_result?.claims).toContainEqual(expect.objectContaining({ text: claim.text, status: "ok" }));
    await buyer.reload();
    await expect(negotiation.firewallRow(claim.text)).toContainText("verified");
    await negotiation.submitForApproval();
    await expect(negotiation.state()).toHaveText("WAITING_APPROVAL");
  });

  test("buyer cannot approve a high-risk item", async ({ buyer, admin, buyerApi, adminApi }) => {
    const negotiation = new NegotiationPage(buyer);
    const opportunity = await quoteOpportunity(buyerApi, "Crestline Distribution", GLOVES, GLOVES_LINE);
    const id = await startNegotiation(buyer, opportunity.id);
    await targetAndDraft(buyer);
    // The tier comes from the stored landed reference, 0.488333 (0.55 ex 20% tax plus 0.03
    // freight), never from the 0.55 the draft cites (#627). The 0.455 target is 6.8% under it,
    // inside the 12% limit when set; the admin then tightens the limit to 5%, so the submitted
    // ask is above it and tiers high.
    await adminApi.json("PUT", "/policy", { max_concession_pct: "5" });
    try {
      await negotiation.submitForApproval();
      await expect(negotiation.state()).toHaveText("WAITING_APPROVAL");

      const asBuyer = (await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`)).approvals.at(-1);
      if (asBuyer === undefined) throw new Error("Submit created no approval");
      expect(asBuyer.status).toBe("pending");
      expect(asBuyer.risk_tier).toBe("high");
      expect(asBuyer.why_this_tier).toEqual(["concession_above_limit"]);
      expect(asBuyer.allowed_actions).toEqual([]);
      await expect(negotiation.approveButton()).toBeDisabled();

      const problem = await buyerApi.expectProblem("POST", `/approvals/${asBuyer.id}/approve`, 403);
      expect(problem.detail).toBe("requires approval.decide.high");

      const asAdmin = (await adminApi.json<Negotiation>("GET", `/negotiations/${id}`)).approvals.at(-1);
      expect(asAdmin?.allowed_actions).toEqual(["approve", "reject"]);
      await admin.goto(`/negotiations/${id}`);
      await expect(new NegotiationPage(admin).approveButton()).toBeEnabled();

      const after = await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`);
      expect(after.state).toBe("WAITING_APPROVAL");
      expect(after.approvals.at(-1)?.status).toBe("pending");
    } finally {
      await adminApi.json("PUT", "/policy", { max_concession_pct: "12" });
    }
  });

  test("close lost cancels the savings event", async ({ buyer, buyerApi }) => {
    const negotiation = new NegotiationPage(buyer);
    // Against Crestline's 3.10 per litre baseline for sanitizer.
    const opportunity = await quoteOpportunity(buyerApi, "Meridian Supplies", SANITIZER, plainLine("2.95", "L"));
    const id = await startNegotiation(buyer, opportunity.id);
    await negotiation.setTarget("2.80", "2.90");
    await expect(negotiation.state()).toHaveText("TARGET_SET");

    const identified = (await buyerApi.json<SavingsEvent[]>("GET", "/savings/events")).find(
      (event) =>
        event.supplier_name === "Meridian Supplies" && event.item_name === opportunity.item.name && event.status === "identified",
    );
    if (identified === undefined) throw new Error("The new Meridian opportunity has no identified savings event");

    // The workspace offers "Close as lost" once the supplier has answered (COUNTER or REJECT); the
    // state machine also lets the buyer walk away earlier, which only the API exposes.
    const closed = await buyerApi.json<{ state: string; closed_outcome: string; savings_event_id: string; savings_status: string }>(
      "POST",
      `/negotiations/${id}/close`,
      { outcome: "lost" },
    );
    expect(closed).toMatchObject({ state: "CLOSED", closed_outcome: "lost", savings_event_id: identified.id, savings_status: "cancelled" });

    await buyer.reload();
    await expect(negotiation.state()).toHaveText("CLOSED");
    await expect(buyer.getByText(/^Closed lost/)).toBeVisible();
    expect((await buyerApi.json<Opportunity>("GET", `/opportunities/${opportunity.id}`)).status).toBe("lost");

    const event = (await buyerApi.json<SavingsEvent[]>("GET", "/savings/events")).find((one) => one.id === identified.id);
    expect(event?.status).toBe("cancelled");
    await buyer.goto("/savings");
    await expect(buyer.getByTestId(`savings-event-row-${identified.id}`)).toContainText("Cancelled");
  });

  test("edit target from the approval bar withdraws the approval and reopens the target step", async ({
    buyer,
    buyerApi,
  }) => {
    const negotiation = new NegotiationPage(buyer);
    const opportunity = await quoteOpportunity(buyerApi, "Bluepeak Logistics", GLOVES, GLOVES_LINE);
    const id = await startNegotiation(buyer, opportunity.id);
    await targetAndDraft(buyer);
    await negotiation.submitForApproval();
    await expect(negotiation.state()).toHaveText("WAITING_APPROVAL");

    // On a phone (#799): back to Home, the risk as a tag, and large Reject and Approve.
    await buyer.setViewportSize({ width: 390, height: 844 });
    await expect(buyer.getByRole("link", { name: "‹ Home" })).toBeVisible();
    await expect(buyer.getByText("Medium risk", { exact: true })).toBeVisible();
    const approveBox = await negotiation.approveButton().boundingBox();
    expect(approveBox?.height ?? 0).toBeGreaterThanOrEqual(44);
    await buyer.setViewportSize({ width: 1280, height: 720 });

    // The buyer asked, so someone else decides; taking the ask back to its target is still theirs.
    await expect(negotiation.approveButton()).toBeDisabled();
    await negotiation.editTarget("0.46");
    await expect(negotiation.state()).toHaveText("TARGET_SET");

    const after = await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`);
    expect(after.target_price).toBe("0.460000");
    expect(after.approvals.at(-1)?.status).toBe("cancelled");
  });

  test("a counter that fails its checks is classified by hand and reaches COUNTER", async ({
    buyer,
    buyerApi,
    adminApi,
  }) => {
    const negotiation = new NegotiationPage(buyer);
    // Order independent (#780): the scan keeps one opportunity per item, supplier and best quote
    // line, so after earlier tests have walked the Meridian gloves pair (won, then left waiting
    // for approval) a new quote at the same price raises no open opportunity. This test starts
    // from the seed it was written against instead of relying on a retry to reseed. It runs last.
    await freshSeed();
    // The recorded gloves ask and the recorded 0.468 reply replay only for this exact text, so the
    // negotiation repeats test 1's Meridian gloves line.
    const opportunity = await quoteOpportunity(buyerApi, "Meridian Supplies", GLOVES, GLOVES_LINE);
    const id = await startNegotiation(buyer, opportunity.id);
    await targetAndDraft(buyer);
    await negotiation.submitForApproval();
    await expect(negotiation.state()).toHaveText("WAITING_APPROVAL");
    const approval = (await adminApi.json<Negotiation>("GET", `/negotiations/${id}`)).approvals.at(-1);
    if (approval === undefined) throw new Error("Submit created no approval");
    await adminApi.json("POST", `/approvals/${approval.id}/approve`, {});
    await buyerApi.json("POST", `/negotiations/${id}/send`);
    await buyerApi.json("POST", `/negotiations/${id}/mark-sent`, {});

    // Meridian's newest gloves quote is in cases with no known pack, so the reply's price has no
    // reference it can be landed against and the automated checks refuse the counter.
    await buyerApi.json("POST", "/quotes", {
      supplier_id: opportunity.supplier.id,
      reference: unique("neg-quote-case"),
      quoted_at: new Date().toISOString().slice(0, 10),
      currency: "USD",
      lines: [
        {
          line_no: 1,
          line_type: "goods",
          supplier_description: GLOVES,
          canonical_item_id: opportunity.item.id,
          currency: "USD",
          payment_terms: "Net 30",
          ...GLOVES_LINE,
          quoted_unit: "case",
        },
      ],
    });
    await buyerApi.runJobs();

    const raw = await readFile(path.resolve(import.meta.dirname, "..", "fixtures", "files", "reply_counter_0468.eml"));
    const res = await ingestEmail(Buffer.from(raw.toString("utf8").replace("{{MESSAGE_ID}}", unique("reply"))));
    expect(res.status).toBe(201);
    await expect(async () => {
      await buyer.reload();
      await expect(negotiation.state()).toHaveText("SUPPLIER_RESPONSE");
      await expect(buyer.getByRole("list", { name: /failed checks/i })).toBeVisible();
    }).toPass({ timeout: 60_000, intervals: [2_000] });
    await expect(buyer.getByText(/classification in progress/i)).toHaveCount(0);

    const form = buyer.getByRole("form", { name: /classify reply/i });
    await form.getByRole("radio", { name: "Counter" }).check();
    await form.getByLabel("Counter price").fill("0.468");
    await form.getByRole("button", { name: /classify reply/i }).click();
    await expect(negotiation.state()).toHaveText("COUNTER");

    const after = await buyerApi.json<Negotiation>("GET", `/negotiations/${id}`);
    expect(after.state).toBe("COUNTER");
    const open = await buyerApi.json<ReviewItem[]>("GET", "/review?status=open&subject_type=negotiation_message");
    expect(open.filter((item) => item.reason === "reply_classification" && after.messages.some((m) => m.id === item.subject_id))).toEqual([]);

    // "Not a counter?" (#785): the buyer reads it again as a decline, and it goes to REJECT.
    await negotiation.reclassifyCounter("Decline");
    await expect(negotiation.state()).toHaveText("REJECT");
  });
});

