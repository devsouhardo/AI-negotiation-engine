import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Contract = components["schemas"]["ContractOut"];

export type ContractsTableProps = {
  contracts: Contract[];
  supplierNames: ReadonlyMap<string, string>;
};

const COLUMNS = [
  "ID",
  "Supplier",
  "Effective",
  "Expires",
  "Pricing",
  "Min volume",
  "Terms",
  "Renewal",
  "Adjustment",
  "Confidentiality",
] as const;

const DATE_FORMAT: Intl.DateTimeFormatOptions = {
  year: "numeric",
  month: "short",
  day: "2-digit",
  timeZone: "UTC",
};

function dateLabel(value: string | null): string {
  if (value === null) return "Not set";
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(date.valueOf())
    ? value
    : new Intl.DateTimeFormat("en-US", DATE_FORMAT).format(date);
}

function clauseText(contract: Contract, kind: string): string {
  const constraint = contract.constraints.find((item) => item.kind === kind);
  return constraint?.clause_text ?? "None stated";
}

function confidentialityText(contract: Contract): {
  confidential: boolean;
  text: string;
} {
  const constraint = contract.constraints.find(
    (item) => item.kind === "confidentiality",
  );
  const confidential = constraint?.value.pricing_confidential === true;
  return {
    confidential,
    text: confidential ? "Pricing confidential" : "None",
  };
}

function expiryBadge(contract: Contract): ReactElement | null {
  const days = contract.days_to_expiry;
  const expiringSoon =
    contract.expiry_status === "active" &&
    days !== null &&
    days >= 0 &&
    days <= 45;
  const expired = contract.expiry_status === "expired";
  const renewed = contract.expiry_status === "auto_renewed";
  if (!expiringSoon && !expired && !renewed && !contract.renewal_notice_missed)
    return null;
  return (
    <>
      {expiringSoon ? (
        <span
          className="mt-1 block font-medium text-warn"
          data-expiry-state="soon"
        >
          expires in {days}d
        </span>
      ) : null}
      {expired ? (
        <span
          className="mt-1 block font-medium text-bad"
          data-expiry-state="expired"
        >
          {days === null ? "expired" : `expired ${String(-days)}d ago`}
        </span>
      ) : null}
      {renewed ? (
        <span
          className="mt-1 block font-medium text-warn"
          data-expiry-state="renewed"
        >
          auto-renewed to {dateLabel(contract.renewed_until)}
        </span>
      ) : null}
      {contract.renewal_notice_missed ? (
        <span
          className="mt-1 block font-medium text-bad"
          data-expiry-state="missed"
        >
          notice window missed
        </span>
      ) : null}
    </>
  );
}

export function ContractsTable({
  contracts,
  supplierNames,
}: ContractsTableProps): ReactElement {
  return (
    <div
      className="overflow-x-auto"
      tabIndex={0}
      aria-label="Contracts"
    >
      {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
      <table className="w-full min-w-[1100px] border-collapse text-[11px]">
        <thead>
          <tr className="border-b border-line text-left text-mut">
            {COLUMNS.map((column) => (
              <th className="whitespace-nowrap py-2 pr-3 font-normal" key={column}>
                {column}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {contracts.map((contract) => {
            const confidentiality = confidentialityText(contract);
            return (
              <tr
                className="border-b border-line/60 align-top"
                key={contract.id}
              >
                <td className="whitespace-nowrap py-3 pr-3 font-mono text-mut">
                  <a
                    className="underline hover:text-fg"
                    href={`/contracts/${contract.id}`}
                  >
                    {contract.reference ?? contract.id.slice(0, 8)}
                  </a>
                </td>
                <td className="py-3 pr-3">
                  {supplierNames.get(contract.supplier_id) ??
                    contract.supplier_id.slice(0, 8)}
                </td>
                <td className="whitespace-nowrap py-3 pr-3 text-mut">
                  {dateLabel(contract.effective_at)}
                </td>
                <td className="whitespace-nowrap py-3 pr-3">
                  <span>{dateLabel(contract.expires_at)}</span>
                  {expiryBadge(contract)}
                </td>
                <SummaryCell text={clauseText(contract, "pricing")} />
                <SummaryCell text={clauseText(contract, "min_volume")} />
                <SummaryCell text={clauseText(contract, "payment_terms")} />
                <SummaryCell text={clauseText(contract, "renewal")} />
                <SummaryCell text={clauseText(contract, "price_adjustment")} />
                <td className="max-w-44 py-3 pr-3">
                  <span
                    className={
                      confidentiality.confidential ? "text-warn" : "text-mut"
                    }
                    title={confidentiality.text}
                  >
                    {confidentiality.text}
                  </span>
                  {confidentiality.confidential ? (
                    <span className="mt-1 block text-mut">
                      sets do-not-cite on supplier
                    </span>
                  ) : null}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function SummaryCell({ text }: { text: string }): ReactElement {
  return (
    <td className="max-w-48 py-3 pr-3">
      <span className="line-clamp-2" title={text}>
        {text}
      </span>
    </td>
  );
}
