import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { formatNumber } from "@/lib/format";
import { reasonText } from "@/lib/reasonCodes";

import type { FirewallClaim } from "./ClaimMarks";

type PolicySummary = components["schemas"]["NegotiationPolicySummary"];

export type PolicyCheck = { text: string; state: "pass" | "fail" | "pending" };

type Violation = { code: string; actual: unknown };

/** `approval.policy_result.violations`, or null when no policy result exists yet. */
function violationsOf(result: Record<string, unknown> | null | undefined): Violation[] | null {
  const raw = result?.["violations"];
  if (!Array.isArray(raw)) return null;
  return raw.flatMap((entry): Violation[] => {
    if (typeof entry !== "object" || entry === null) return [];
    const { code, actual } = entry as { code?: unknown; actual?: unknown };
    return typeof code === "string" ? [{ code, actual }] : [];
  });
}

const PCT_CODES = new Set(["concession_exceeds_limit", "reference_price_missing"]);
const TERMS_CODES = new Set(["terms_exceed_max"]);
const SCORE_CODES = new Set(["supplier_score_unknown", "supplier_score_below_min"]);

/**
 * The tenant's policy limits as sentences, each passed, failed or not checked yet.
 * Verdicts come only from the API: the approval's stored `policy_result` (app/rules/
 * policy.py) and the firewall's own claim statuses. Before an approval exists the
 * limits read as not checked yet; the browser never decides a pass on its own.
 */
export function policyChecks({
  summary,
  policyResult,
  claims,
}: {
  summary: PolicySummary;
  policyResult: Record<string, unknown> | null | undefined;
  claims: ReadonlyArray<FirewallClaim>;
}): PolicyCheck[] {
  const violations = violationsOf(policyResult);
  const pct = formatNumber(summary.max_concession_pct);
  const failed = (codes: ReadonlySet<string>): Violation | undefined =>
    violations?.find((violation) => codes.has(violation.code));
  const verdict = (codes: ReadonlySet<string>): PolicyCheck["state"] =>
    violations === null ? "pending" : failed(codes) ? "fail" : "pass";

  const concession = failed(PCT_CODES);
  const score = failed(SCORE_CODES);
  const checks: PolicyCheck[] = [
    {
      state: verdict(PCT_CODES),
      text:
        concession?.code === "reference_price_missing"
          ? "No reference price to measure the ask against"
          : concession !== undefined && typeof concession.actual === "string"
            ? `Ask is ${formatNumber(concession.actual)}% off, past the ${pct}% concession limit`
            : `Ask is inside the ${pct}% concession limit`,
    },
    {
      state: verdict(TERMS_CODES),
      text: failed(TERMS_CODES)
        ? `Payment terms are longer than Net ${String(summary.payment_terms_max_days)}`
        : `Payment terms within Net ${String(summary.payment_terms_max_days)}`,
    },
    {
      state: verdict(SCORE_CODES),
      text:
        score?.code === "supplier_score_unknown"
          ? "Supplier has no score yet, and policy needs one"
          : score !== undefined
            ? `Supplier score is below ${String(summary.min_supplier_score)}`
            : `Supplier score at or above ${String(summary.min_supplier_score)}`,
    },
    claims.some((claim) => claim.status === "excluded")
      ? { state: "fail", text: "Do-not-cite data is in the text" }
      : { state: "pass", text: "No do-not-cite data in the text" },
  ];
  const known = new Set([...PCT_CODES, ...TERMS_CODES, ...SCORE_CODES]);
  for (const violation of violations ?? []) {
    if (!known.has(violation.code)) {
      checks.push({ state: "fail", text: reasonText(violation.code).replace(/\.$/u, "") });
    }
  }
  return checks;
}

const MARK: Record<PolicyCheck["state"], { sign: string; className: string; word: string }> = {
  pass: { sign: "✓", className: "text-ok", word: "passed" },
  fail: { sign: "!", className: "text-need", word: "failed" },
  pending: { sign: "·", className: "text-idle", word: "not checked yet" },
};

function headline(checks: readonly PolicyCheck[]): string {
  const failed = checks.filter((check) => check.state === "fail").length;
  if (failed > 0) return `${String(failed)} not met`;
  if (checks.some((check) => check.state === "pending")) return "checked when you submit";
  return "all pass";
}

/** "Policy checks" in words with check marks, beside the draft. */
export function PolicyChecks({ checks }: { checks: readonly PolicyCheck[] }): ReactElement {
  return (
    <section
      data-testid="policy-line"
      aria-label="Policy checks"
      className="rounded-[9px] border border-line px-3 py-2.5"
    >
      <div className="mb-1 flex justify-between gap-3 text-[10.5px] text-dim">
        <h3 className="font-normal">Policy checks</h3>
        <span>{headline(checks)}</span>
      </div>
      <ul className="text-xs">
        {checks.map((check) => (
          <li
            key={check.text}
            data-state={check.state}
            className={`grid grid-cols-[16px_1fr] gap-1.5 py-1 ${check.state === "fail" ? "text-fg" : "text-mut"}`}
          >
            <span aria-hidden="true" className={MARK[check.state].className}>
              {MARK[check.state].sign}
            </span>
            <span>
              {check.text}
              <span className="sr-only">, {MARK[check.state].word}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
