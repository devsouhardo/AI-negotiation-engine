import { describe, expect, it } from "vitest";

import { policyChecks } from "./PolicyChecks";
import { riskSentence } from "./risk";

const summary = {
  max_concession_pct: "12.00",
  min_supplier_score: 60,
  payment_terms_max_days: 60,
  policy_floor: "4.312000",
};

describe("riskSentence", () => {
  it("explains the tier, its reason and who decides", () => {
    expect(
      riskSentence({
        tier: "medium",
        reasons: ["ordinary_price_delivery_or_terms_ask"],
        maxConcessionPct: "12.00",
      }),
    ).toBe("medium risk: an ordinary price ask inside your 12% limit, so a buyer or admin can approve");
    expect(
      riskSentence({
        tier: "high",
        reasons: ["concession_above_limit", "strategic_supplier", "brand_new_code"],
        maxConcessionPct: "5",
      }),
    ).toBe("high risk: the ask goes past your 5% limit and this is a strategic supplier, so only an admin can approve");
  });

  it("says when policy approved it and when nothing is scored yet", () => {
    expect(riskSentence({ tier: "low", reasons: [], maxConcessionPct: null, auto: true })).toBe(
      "low risk, so policy approved it on its own",
    );
    expect(riskSentence({ tier: null, reasons: [], maxConcessionPct: "12" })).toBe(
      "risk is scored when you submit for approval",
    );
  });
});

describe("policyChecks", () => {
  it("passes every limit the stored policy result did not break", () => {
    const checks = policyChecks({ summary, policyResult: { ok: true, violations: [] }, claims: [] });
    expect(checks).toEqual([
      { state: "pass", text: "Ask is inside the 12% concession limit" },
      { state: "pass", text: "Payment terms within Net 60" },
      { state: "pass", text: "Supplier score at or above 60" },
      { state: "pass", text: "No do-not-cite data in the text" },
    ]);
  });

  it("fails the broken limits in words, with the API's own numbers", () => {
    const checks = policyChecks({
      summary,
      policyResult: {
        ok: false,
        violations: [
          { code: "concession_exceeds_limit", limit: "12.00", actual: "17.24" },
          { code: "supplier_score_unknown" },
          { code: "volume_commitment_not_allowed" },
        ],
      },
      claims: [{ text: "0.52", status: "excluded" }],
    });
    expect(checks.filter((check) => check.state === "fail").map((check) => check.text)).toEqual([
      "Ask is 17.24% off, past the 12% concession limit",
      "Supplier has no score yet, and policy needs one",
      "Do-not-cite data is in the text",
      "Policy does not allow volume commitments",
    ]);
  });

  it("leaves the limits unchecked before an approval exists", () => {
    const checks = policyChecks({ summary, policyResult: null, claims: [] });
    expect(checks.slice(0, 3).every((check) => check.state === "pending")).toBe(true);
    expect(checks[3]?.state).toBe("pass");
  });
});
