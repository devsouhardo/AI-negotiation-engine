import { describe, expect, it } from "vitest";

import {
  REVIEW_KINDS,
  answeredSentence,
  describeReview,
  groupReviews,
  reviewAge,
  type ReviewFacts,
  type ReviewKind,
} from "./reviewKinds";

const NO_NAMES: ReviewFacts["names"] = {
  supplier_name: null,
  item_name: null,
  base_unit: null,
  sender_address: null,
  pack_name: null,
  proposed_units: null,
  quote_text: null,
  quote_reference: null,
};

function facts(
  kind: ReviewKind,
  subject_type: string,
  reason: string,
  subject_summary: string | null = null,
  payload: ReviewFacts["payload"] = null,
  names: Partial<ReviewFacts["names"]> = {},
): ReviewFacts {
  return { kind, subject_type, reason, subject_summary, payload, names: { ...NO_NAMES, ...names } };
}

const actions = (item: ReviewFacts): string[] =>
  describeReview(item).answers.map((answer) => answer.action);

describe("describeReview per kind", () => {
  it("pack on a supplier item asks the supplier's pack size and quotes the supplier text", () => {
    const pack = describeReview(
      facts(
        "pack_unresolved",
        "catalog_item",
        "Normalization requires review: pack_unconfirmed",
        "Nitrile gloves, medium, case of 10 boxes · Crestline Distribution",
        null,
        {
          supplier_name: "Crestline Distribution",
          item_name: "Nitrile gloves, medium",
          base_unit: "each",
          quote_text: "Nitrile gloves, medium, case of 10 boxes",
        },
      ),
    );
    expect(pack.question).toBe("How many units are in one Crestline Distribution pack of Nitrile gloves, medium?");
    expect(pack.blocks).toBe("comparison");
    expect(pack.context).toBe("Nitrile gloves, medium");
    expect(pack.evidence).toEqual([
      { source: "supplier", label: "Crestline Distribution item", text: "Nitrile gloves, medium, case of 10 boxes" },
      { source: "yours", label: "Your item", text: "Nitrile gloves, medium" },
    ]);
    expect(pack.answers.map((answer) => answer.action)).toEqual(["confirm_pack", "discard"]);
  });

  it("a pack with proposed units asks yes or no, quoting the quote line that names the pack", () => {
    const pack = describeReview(
      facts("pack_unresolved", "item_pack", "Normalization requires review: pack_unconfirmed", "Nitrile gloves, medium", null, {
        supplier_name: "Crestline",
        item_name: "Nitrile gloves, medium",
        base_unit: "each",
        pack_name: "case",
        proposed_units: "1000.000000",
        quote_text: "Nitrile gloves medium, case of 10 boxes x 100, 470.00 USD",
        quote_reference: "SQ-2031-C",
      }),
    );
    expect(pack.question).toBe("Is 1 Crestline case 1,000 each?");
    expect(pack.context).toBe("Nitrile gloves, medium");
    expect(pack.evidence).toEqual([
      { source: "supplier", label: "Crestline quote SQ-2031-C", text: "Nitrile gloves medium, case of 10 boxes x 100, 470.00 USD" },
      { source: "yours", label: "Your item", text: "Nitrile gloves, medium" },
    ]);
    expect(pack.answers).toEqual([
      { action: "confirm_proposed_pack", label: "Yes, 1 case = 1,000 each" },
      { action: "confirm_pack", label: "Confirm pack size" },
      { action: "discard", label: "Dismiss with this reason" },
    ]);
  });

  it("pack on one of your item packs names your item", () => {
    const pack = describeReview(
      facts("pack_unresolved", "item_pack", "Normalization requires review: pack_unconfirmed", "Nitrile gloves, medium"),
    );
    expect(pack.question).toBe("How many units are in one pack of Nitrile gloves, medium?");
    expect(pack.evidence).toEqual([{ source: "yours", label: "Your item", text: "Nitrile gloves, medium" }]);
  });

  it("tax offers both treatments only on a quote line, which is the only subject the API accepts", () => {
    const line = facts("tax_unresolved", "quote_line", "Normalization requires review: tax_unknown", "Stretch film 500mm");
    expect(describeReview(line).question).toBe("Does the price for Stretch film 500mm include tax?");
    expect(describeReview(line).evidence).toEqual([
      { source: "supplier", label: "Quote line", text: "Stretch film 500mm" },
    ]);
    expect(actions(line)).toEqual(["tax_excluded", "tax_included", "discard"]);
    expect(actions(facts("tax_unresolved", "canonical_item", "Normalization requires review: tax_unknown"))).toEqual([
      "discard",
    ]);
  });

  it("sender mismatch explains each check in words and offers to file it under a supplier", () => {
    const sender = describeReview(
      facts("sender_mismatch", "document", "unauthenticated_headers, lookalike_domain", "Invoice from Apex Packaging"),
    );
    expect(sender.question).toBe("Is this email really from the supplier it names?");
    expect(sender.blocks).toBe("document");
    expect(sender.why).toContain("could not be authenticated");
    expect(sender.why).toContain("looks like one of your suppliers'");
    expect(sender.why).not.toMatch(/_/);
    expect(sender.evidence).toContainEqual({
      source: "supplier",
      label: "Email subject",
      text: "Invoice from Apex Packaging",
    });
    expect(sender.answers.map((answer) => answer.action)).toEqual(["attribute_supplier", "discard"]);
    expect(describeReview(facts("sender_mismatch", "document", "ambiguous_domain")).question).toBe(
      "Which supplier sent this email?",
    );
  });

  it("sender mismatch names the supplier the email claims and the address it came from", () => {
    const sender = describeReview(
      facts("sender_mismatch", "document", "display_name_claims_known_supplier", "Invoice from Apex Packaging", null, {
        supplier_name: "Apex Packaging Co",
        sender_address: "billing@apex-pack-billing.example",
      }),
    );
    expect(sender.question).toBe("Is this email really from Apex Packaging Co?");
    expect(sender.context).toBe("Sent from billing@apex-pack-billing.example");
    expect(sender.evidence).toContainEqual({ source: "supplier", label: "Sent from", text: "billing@apex-pack-billing.example" });
  });

  it("item match names the supplier item and your closest items, without scores", () => {
    const match = describeReview(
      facts(
        "item_match",
        "catalog_item",
        "Map this item: Gloves nitrile M has 3 price rows with no canonical item",
        "Gloves nitrile M · Crestline Distribution",
        { candidates: [{ canonical_item_id: "a", name: "Nitrile gloves, medium", score: 0.81 }, { name: "Vinyl gloves" }] },
      ),
    );
    expect(match.question).toBe("Which of your items is Crestline Distribution's Gloves nitrile M?");
    expect(match.why).toContain("3 price rows");
    expect(match.evidence).toEqual([
      { source: "supplier", label: "Crestline Distribution item", text: "Gloves nitrile M" },
      { source: "yours", label: "Closest of your items", text: "Nitrile gloves, medium; Vinyl gloves" },
    ]);
    expect(match.answers.map((answer) => answer.action)).toEqual(["link_item", "discard"]);
  });

  it("low confidence reads per reason: a reply, a scan, skipped lines", () => {
    const reply = facts("low_confidence_extraction", "negotiation_message", "reply_classification");
    expect(describeReview(reply).question).toBe("What did the supplier answer?");
    expect(describeReview(reply).blocks).toBe("negotiation");
    expect(actions(reply)).toEqual(["classify_reply", "discard"]);

    const scan = describeReview(facts("low_confidence_extraction", "document", "no_text_layer", "edge-scanned.pdf"));
    expect(scan.question).toBe("This file is a scan with no text APRON can read");
    expect(scan.context).toBe("edge-scanned.pdf");
    expect(scan.answers.map((answer) => answer.action)).toEqual(["discard"]);

    const skipped = describeReview(
      facts("low_confidence_extraction", "document", "lines_skipped: line 2: missing_unit; line 4: no_price"),
    );
    expect(skipped.question).toBe("Some lines in this file were skipped");
    expect(skipped.evidence).toEqual([
      { source: "check", label: "Skipped", text: "line 2: missing unit; line 4: no price" },
    ]);
  });

  it("a blocked draft says which check failed", () => {
    const blocked = describeReview(facts("firewall_blocked", "negotiation_message", "unclaimed number"));
    expect(blocked.blocks).toBe("negotiation");
    expect(blocked.why).toContain("unclaimed number");
    expect(blocked.evidence).toEqual([{ source: "check", label: "Failed check", text: "unclaimed number" }]);
    expect(blocked.answers.map((answer) => answer.action)).toEqual(["discard"]);
  });

  it("contract renewal reads its dates and keeps the alert answers, without dismiss", () => {
    const missed = describeReview(
      facts(
        "contract_renewal",
        "contract",
        "notice deadline 2026-10-01 missed, auto-renews 2026-11-10",
        "CON-11 · Apex Packaging Co",
      ),
    );
    expect(missed.question).toBe("CON-11 auto-renews Nov 10, 2026. Notice deadline passed.");
    expect(missed.blocks).toBe("contracts");
    expect(missed.context).toBe("Apex Packaging Co");
    expect(missed.evidence).toEqual([
      { source: "yours", label: "Contract", text: "CON-11 with Apex Packaging Co" },
      { source: "yours", label: "Notice deadline", text: "Oct 1, 2026" },
      { source: "yours", label: "Renews", text: "Nov 10, 2026" },
    ]);
    expect(missed.answers.map((answer) => answer.action)).toEqual(["acknowledge", "notice_sent"]);

    const due = describeReview(
      facts(
        "contract_renewal",
        "contract",
        "renewal notice due 2026-10-20 (9 days), term ends 2026-11-10",
        "CON-11 · Apex Packaging Co",
      ),
    );
    expect(due.question).toBe("CON-11 renewal notice is due Oct 20, 2026, in 9 days");
  });

  it("contract expiry counts the days and only acknowledges", () => {
    const expiry = facts("contract_expiry", "contract", "contract expires 2026-11-10 (1 days)", "CON-11 · Apex Packaging Co");
    expect(describeReview(expiry).question).toBe("CON-11 expires in 1 day");
    expect(actions(expiry)).toEqual(["acknowledge"]);
  });

  it("a moved baseline blocks savings and acknowledging lets the negotiation go on", () => {
    const baseline = describeReview(
      facts("baseline_changed", "opportunity", "Baseline changed: the saving this negotiation was opened on no longer holds"),
    );
    expect(baseline.blocks).toBe("savings");
    expect(baseline.answers.map((answer) => answer.action)).toEqual(["acknowledge", "discard"]);
    expect(baseline.after).toMatch(/submitted and sent/);
    expect(baseline.question).toBe("The baseline moved; the asked saving no longer holds");

    const named = describeReview(
      facts("baseline_changed", "opportunity", "Baseline changed", null, null, {
        supplier_name: "Bluepeak Industrial",
        item_name: "Stretch film",
      }),
    );
    expect(named.question).toBe("Stretch film baseline moved; the asked saving no longer holds");
    expect(named.context).toBe("Bluepeak Industrial");
  });

  it("an invoice above the agreed price shows both prices as the API wrote them", () => {
    const realized = describeReview(
      facts("other", "savings_event", "agreed_price_not_honoured: agreed 4.680 observed 4.850"),
    );
    expect(realized.question).toBe("Invoiced 4.850, you agreed 4.680");
    expect(realized.blocks).toBe("savings");
    expect(realized.evidence).toEqual([
      { source: "supplier", label: "Invoiced, per unit", text: "4.850" },
      { source: "yours", label: "Agreed, per unit", text: "4.680" },
    ]);

    const named = describeReview(
      facts("other", "savings_event", "agreed_price_not_honoured: agreed 4.680 observed 4.850", null, null, {
        supplier_name: "Bluepeak Industrial",
        item_name: "Stretch film",
      }),
    );
    expect(named.question).toBe("Bluepeak Industrial invoiced 4.850, you agreed 4.680");
    expect(named.context).toBe("Stretch film");
  });

  it("no kind puts a code on screen", () => {
    for (const kind of REVIEW_KINDS) {
      const described = describeReview(facts(kind, "document", "some_internal_code", "a_file.pdf"));
      expect(described.question, kind).not.toMatch(/some_internal_code|_code/);
      expect(described.why, kind).not.toMatch(/_/);
      expect(described.after, kind).not.toBe("");
    }
  });
});

describe("groupReviews", () => {
  it("orders groups by what they block and keeps the API order inside a group", () => {
    const items = [
      { id: "c", ...facts("contract_expiry", "contract", "contract expires 2026-11-10 (30 days)") },
      { id: "p1", ...facts("pack_unresolved", "item_pack", "x") },
      { id: "d", ...facts("sender_mismatch", "document", "lookalike_domain") },
      { id: "p2", ...facts("tax_unresolved", "quote_line", "x") },
      { id: "s", ...facts("other", "savings_event", "x") },
    ];
    expect(groupReviews(items).map((group) => [group.blocks, group.items.map((item) => item.id)])).toEqual([
      ["comparison", ["p1", "p2"]],
      ["document", ["d"]],
      ["savings", ["s"]],
      ["contracts", ["c"]],
    ]);
  });
});

describe("answeredSentence", () => {
  it("says what the answer was", () => {
    expect(answeredSentence({ action: "confirm_pack", units_per_pack: "1000.000000" })).toBe("1,000 units per pack");
    expect(answeredSentence({ action: "discard", reason: "Duplicate" })).toBe("Dismissed: Duplicate");
    expect(answeredSentence({ action: "confirm_tax", tax_included: true, tax_rate: "0.1" })).toBe(
      "Tax included at a rate of 0.1",
    );
    expect(answeredSentence({ action: "notice_sent", sent_on: "2026-10-01" })).toBe("Notice sent on Oct 1, 2026");
    expect(answeredSentence(null)).toBeNull();
  });
});

describe("reviewAge", () => {
  it("reads in days", () => {
    expect([0, 1, 4].map(reviewAge)).toEqual(["today", "1 day", "4 days"]);
  });
});
