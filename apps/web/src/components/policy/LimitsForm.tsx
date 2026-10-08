import type { ReactElement } from "react";

import { formatNumber } from "@/lib/format";

import type { DraftField, PolicyDraft } from "./policyDraft";

export type LimitsFormProps = {
  draft: PolicyDraft;
  /** The tenant's base currency; the spend threshold is stored and compared in it. */
  currency: string;
  readOnly: boolean;
  onChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
};

type RangeRow = {
  field: "max_concession_pct" | "min_supplier_score" | "spend_high_threshold" | "payment_terms_max_days";
  label: string;
  min: number;
  max: number;
  step: number;
  shown: (value: number, currency: string) => string;
};

const RANGES: RangeRow[] = [
  {
    field: "max_concession_pct",
    label: "Max price concession ask",
    min: 0,
    max: 30,
    step: 1,
    shown: (value) => `${String(value)}% of quoted price`,
  },
  {
    field: "min_supplier_score",
    label: "Minimum supplier score to negotiate",
    min: 0,
    max: 100,
    step: 1,
    shown: (value) => String(value),
  },
  {
    field: "spend_high_threshold",
    label: "Spend per order above which risk is High",
    min: 5000,
    max: 100000,
    step: 5000,
    shown: (value, currency) => `${formatNumber(String(value))} ${currency}`,
  },
  {
    field: "payment_terms_max_days",
    label: "Max payment terms offered",
    min: 15,
    max: 90,
    step: 15,
    shown: (value) => `Net ${String(value)}`,
  },
];

export function LimitsForm({ draft, currency, readOnly, onChange }: LimitsFormProps): ReactElement {
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Limits"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full text-xs">
        <tbody>
          {RANGES.map((row) => (
            <tr key={row.field} className="border-b border-line/60 last:border-b-0">
              <td className="py-2 pr-3 align-top">
                <label htmlFor={`policy-${row.field}`}>{row.label}</label>
              </td>
              <td className="py-2">
                <input
                  id={`policy-${row.field}`}
                  type="range"
                  min={row.min}
                  max={row.max}
                  step={row.step}
                  value={draft[row.field]}
                  disabled={readOnly}
                  onChange={(event) => {
                    onChange(row.field, Number(event.target.value));
                  }}
                  className="align-middle w-24 max-w-full"
                />{" "}
                <b>{row.shown(draft[row.field], currency)}</b>
              </td>
            </tr>
          ))}
          <tr className="border-b border-line/60">
            <td className="py-2 pr-3">
              <label htmlFor="policy-allow_volume_commitments">AI may propose volume commitments</label>
            </td>
            <td className="py-2">
              <input
                id="policy-allow_volume_commitments"
                type="checkbox"
                checked={draft.allow_volume_commitments}
                disabled={readOnly}
                onChange={(event) => {
                  onChange("allow_volume_commitments", event.target.checked);
                }}
              />{" "}
              {draft.allow_volume_commitments ? "yes (always High risk)" : "no"}
            </td>
          </tr>
          <tr>
            <td className="py-2 pr-3">
              <label htmlFor="policy-allow_contract_changes">AI may propose contract changes</label>
            </td>
            <td className="py-2 text-mut">
              <input id="policy-allow_contract_changes" type="checkbox" checked={false} disabled readOnly />{" "}
              never (Critical, admin only)
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  );
}
