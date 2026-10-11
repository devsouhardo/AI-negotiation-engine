import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";

import { ClauseQuote } from "./ClauseQuote";

type Contract = components["schemas"]["ContractOut"];

export type ConstraintListProps = {
  contract: Contract;
  onlyUsed?: boolean;
};

function kindLabel(kind: string): string {
  return kind.replaceAll("_", " ");
}

export function ConstraintList({
  contract,
  onlyUsed = false,
}: ConstraintListProps): ReactElement | null {
  if (contract.constraints.length === 0) {
    return (
      <p className="mt-4 text-xs text-mut">
        No terms read from this contract yet. Terms appear once APRON has read
        the document; open it from Documents to see where it is.
      </p>
    );
  }

  const constraints = contract.constraints.filter(
    (constraint) => !onlyUsed || (constraint.used_by?.length ?? 0) > 0,
  );
  if (constraints.length === 0) return null;

  return (
    <ol className="mt-3 divide-y divide-line/60">
      {constraints.map((constraint) => (
        <li className="py-3 first:pt-0" key={constraint.id}>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-mono text-[11px] text-mut">
              {contract.label}
              {constraint.clause_ref === null
                ? ""
                : ` §${constraint.clause_ref}`}
            </span>
            <h3 className="text-xs font-semibold capitalize">
              {kindLabel(constraint.kind)}
            </h3>
            {constraint.needs_review ? (
              <span className="inline-flex flex-wrap items-center gap-x-2 text-[11px]">
                <StatusDot tone="need">Needs review</StatusDot>
                <a
                  className={buttonClass("need", "sm")}
                  href={
                    constraint.review_item_id === undefined ||
                    constraint.review_item_id === null
                      ? "/review"
                      : `/review?item_id=${encodeURIComponent(constraint.review_item_id)}`
                  }
                >
                  Review this term
                </a>
              </span>
            ) : null}
          </div>
          <ClauseQuote
            constraint={constraint}
            documentId={contract.document_id}
          />
          <div className="mt-2 flex flex-wrap gap-x-2 text-[11px]">
            <span className="text-mut">In use:</span>
            {(constraint.used_by ?? []).length === 0 ? (
              <span className="text-mut">nothing depends on it yet</span>
            ) : (
              (constraint.used_by ?? []).map((usage) => (
                <span className="text-mut" key={`${usage.type}:${usage.id ?? usage.label}`}>
                  {usage.type === "opportunity" && usage.id !== null &&
                  usage.id !== undefined ? (
                    <a
                      className="underline hover:text-fg"
                      href={`/opportunities?id=${encodeURIComponent(usage.id)}`}
                    >
                      Opportunity {usage.label}
                    </a>
                  ) : (
                    <>Rule: {usage.label}</>
                  )}
                </span>
              ))
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}
