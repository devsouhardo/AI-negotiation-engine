import type { ReactElement } from "react";

import type { components } from "@/api/types";

type Constraint = components["schemas"]["ContractConstraintOut"];

export type ClauseQuoteProps = {
  constraint: Constraint;
  documentId: string | null;
};

export function ClauseQuote({
  constraint,
  documentId,
}: ClauseQuoteProps): ReactElement {
  const references = [
    constraint.clause_ref === null ? null : `§${constraint.clause_ref}`,
    constraint.page === null ? null : `page ${constraint.page.toString()}`,
  ].filter((value): value is string => value !== null);

  return (
    <figure className="mt-2 border-l border-line pl-3">
      <blockquote className="text-xs leading-5 text-fg">
        {constraint.clause_text}
      </blockquote>
      <figcaption className="mt-1 flex flex-wrap items-center gap-x-3 text-[11px] text-mut">
        <span>{references.length > 0 ? references.join(", ") : "Reference not provided"}</span>
        {documentId === null ? (
          <span>Document unavailable</span>
        ) : (
          <a className="underline hover:text-fg" href={`/documents?highlight=${documentId}`}>
            Open document
          </a>
        )}
      </figcaption>
    </figure>
  );
}
