import type { ReactElement, ReactNode } from "react";

import { formatNumber } from "@/lib/format";

import { LockIcon, Switch } from "./controls";
import type { DraftField, PolicyDraft } from "./policyDraft";

export type LimitsFormProps = {
  draft: PolicyDraft;
  /** The stored values: an edited limit says what it was. */
  saved: PolicyDraft;
  /** The tenant's base currency; the spend threshold is stored and compared in it. */
  currency: string;
  readOnly: boolean;
  onChange: <K extends DraftField>(field: K, value: PolicyDraft[K]) => void;
};

type RangeField = "max_concession_pct" | "min_supplier_score" | "spend_high_threshold" | "payment_terms_max_days";

type RangeRow = {
  field: RangeField;
  label: string;
  /** What the limit changes, in plain words. */
  words: string;
  min: number;
  max: number;
  step: number;
  shown: (value: number, currency: string) => string;
};

const RANGES: RangeRow[] = [
  {
    field: "max_concession_pct",
    label: "Max price concession ask",
    words: "how far below the quoted price an ask may go",
    min: 0,
    max: 30,
    step: 1,
    shown: (value) => `${String(value)}%`,
  },
  {
    field: "min_supplier_score",
    label: "Minimum supplier score",
    words: "below it, APRON does not negotiate",
    min: 0,
    max: 100,
    step: 1,
    shown: (value) => String(value),
  },
  {
    field: "spend_high_threshold",
    label: "High risk above",
    words: "order spend that makes an ask high risk",
    min: 5000,
    max: 100000,
    step: 5000,
    shown: (value, currency) => `${formatNumber(String(value))} ${currency}`,
  },
  {
    field: "payment_terms_max_days",
    label: "Longest payment terms",
    words: "APRON never offers more",
    min: 15,
    max: 90,
    step: 15,
    shown: (value) => `Net ${String(value)}`,
  },
];

/**
 * One limit: its name and plain words, the control, and the value. With `input`, `id` is
 * the native input's and the name labels it; a switch or a fixed value names itself.
 */
export function LimitRow({
  id,
  input = false,
  label,
  words,
  control,
  value,
  columns = "grid-cols-[minmax(0,1fr)_96px_80px] sm:grid-cols-[minmax(0,1fr)_160px_120px]",
}: {
  id: string;
  input?: boolean;
  label: string;
  words: string;
  control: ReactNode;
  value?: ReactNode;
  columns?: string;
}): ReactElement {
  return (
    <div className={`grid items-center gap-3 border-b border-[#161616] py-2.5 last:border-b-0 ${columns}`}>
      <div className="min-w-0">
        {input ? <label htmlFor={id}>{label}</label> : <span>{label}</span>}
        <small id={`${id}-words`} className="block text-[10.5px] text-dim">
          {words}
        </small>
      </div>
      {control}
      {value}
    </div>
  );
}

export function LimitsForm({ draft, saved, currency, readOnly, onChange }: LimitsFormProps): ReactElement {
  const volume = draft.allow_volume_commitments;
  return (
    <div className="text-xs">
      {RANGES.map((row) => {
        const id = `policy-${row.field}`;
        const edited = draft[row.field] !== saved[row.field];
        return (
          <LimitRow
            key={row.field}
            id={id}
            input
            label={row.label}
            words={row.words}
            control={
              <input
                id={id}
                type="range"
                min={row.min}
                max={row.max}
                step={row.step}
                value={draft[row.field]}
                disabled={readOnly}
                aria-describedby={`${id}-words`}
                onChange={(event) => {
                  onChange(row.field, Number(event.target.value));
                }}
                className="w-full accent-fg disabled:opacity-55"
              />
            }
            value={
              <div data-testid={`policy-limit-${row.field}`}>
                <span className="font-mono">{row.shown(draft[row.field], currency)}</span>
                {edited ? (
                  <>
                    {" "}
                    <span className="font-mono text-[10.5px] text-dim">was {row.shown(saved[row.field], currency)}</span>
                  </>
                ) : null}
              </div>
            }
          />
        );
      })}
      <LimitRow
        id="policy-allow_volume_commitments"
        label="AI may propose volume commitments"
        words={volume ? "on: an ask may offer more volume, always high risk" : "off: asks never promise more volume"}
        control={
          <Switch
            label="AI may propose volume commitments"
            describedBy="policy-allow_volume_commitments-words"
            checked={volume}
            disabled={readOnly}
            onChange={(checked) => {
              onChange("allow_volume_commitments", checked);
            }}
          />
        }
        value={<span className="text-mut">{volume ? "Yes" : "No"}</span>}
      />
      <LimitRow
        id="policy-allow_contract_changes"
        label="AI may propose contract changes"
        words="always off; a critical action, admin only"
        control={
          <span className="text-dim">
            <LockIcon />
          </span>
        }
        value={<span className="text-mut">Never</span>}
      />
    </div>
  );
}
