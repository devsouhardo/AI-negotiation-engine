import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { isNotFoundError } from "@/api/client";
import type { components } from "@/api/types";
import { DOCUMENTS_POLL_MS } from "@/components/documents/DocumentsTable";
import { buttonClass } from "@/components/ui/button";
import { StatusDot, StepTrack } from "@/components/ui/status";
import { useNow } from "@/components/ui/StepTimeline";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { openOriginal, originalFailure } from "@/lib/documentOriginal";
import { documentGroup, isInFlight, rowStatus } from "@/lib/documentPipeline";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

import { contractsQuery } from "./ContractList";
import { GRID, KIND_LABEL, contractDay, contractName, termSummary, type Constraint, type Contract } from "./terms";

type Use = components["schemas"]["ContractConstraintUseOut"];

function contractQuery(id: string) {
  return queryOptions({
    queryKey: ["contract", id],
    queryFn: async (): Promise<Contract> => {
      const { data } = await apiClient.GET("/contracts/{contract_id}", { params: { path: { contract_id: id } } });
      if (data === undefined) throw new Error("No contract returned");
      return data;
    },
  });
}

/** "Nov 11, 2025 to Nov 10, 2026 · expires in 29 days", from the API's dates and day count. */
function dateLine(contract: Contract): string {
  const range = `${contractDay(contract.effective_at)} to ${contract.expires_at === null ? "no end date" : contractDay(contract.expires_at)}`;
  const days = contract.days_to_expiry;
  if (contract.expiry_status === "auto_renewed" && contract.renewed_until !== null)
    return `${range} · renewed to ${contractDay(contract.renewed_until)}`;
  if (days === null) return range;
  if (contract.expiry_status === "expired") return `${range} · expired ${String(-days)} days ago`;
  return `${range} · expires in ${days === 1 ? "1 day" : `${days.toString()} days`}`;
}

/** What follows "Renewal notice window missed.": when notice was due (#798), then what happens next. */
function renewalSentence(contract: Contract): string {
  const due = contract.renewal_notice_due === null ? null : `Notice was due ${contractDay(contract.renewal_notice_due)}.`;
  return [due, renewalOutcome(contract)].filter((part) => part !== null).join(" ");
}

function renewalOutcome(contract: Contract): string | null {
  if (contract.expiry_status === "auto_renewed" && contract.renewed_until !== null)
    return `It renewed to ${contractDay(contract.renewed_until)}.`;
  const renewal = contract.constraints.find((constraint) => constraint.kind === "renewal" && !constraint.needs_review);
  const term = renewal?.value.term_months;
  if (contract.expires_at === null || typeof term !== "number") return null;
  return `It renews for ${term.toString()} more months on ${contractDay(contract.expires_at)}.`;
}

function UsedBy({ uses }: { uses: readonly Use[] }): ReactElement {
  if (uses.length === 0) return <>Used by: nothing yet</>;
  return (
    <>
      Used by:{" "}
      {uses.map((use, index) => (
        <span key={`${use.type}:${use.id ?? use.label}`}>
          {index > 0 ? " · " : null}
          {use.type === "opportunity" && typeof use.id === "string" ? (
            <Link to="/opportunities" search={{ id: use.id }} className="underline underline-offset-2 hover:text-fg">
              saving on {use.label}
            </Link>
          ) : (
            use.label
          )}
        </span>
      ))}
    </>
  );
}

function Term({ constraint, documentId }: { constraint: Constraint; documentId: string | null }): ReactElement {
  // The stored file at the clause's page (#798), through the document's short-lived link (#784).
  const original = useMutation({
    mutationFn: (id: string) => openOriginal(id, constraint.page),
  });
  const where = [
    constraint.clause_ref === null ? null : `§${constraint.clause_ref}`,
    constraint.page === null ? null : `page ${constraint.page.toString()}`,
  ].filter((part) => part !== null);
  return (
    <li className="border-b border-[#161616] py-2.5">
      <div className="flex flex-wrap items-center gap-x-2">
        <b className="font-semibold">{KIND_LABEL[constraint.kind]}</b>
        {where.length > 0 ? <span className="font-mono text-[11px] text-dim">{where.join(" · ")}</span> : null}
        {documentId === null ? null : (
          <button
            type="button"
            className="ml-auto text-[11px] underline decoration-[#555] underline-offset-2 disabled:opacity-40"
            disabled={original.isPending}
            onClick={() => {
              original.mutate(documentId);
            }}
          >
            Open at this clause
          </button>
        )}
      </div>
      {original.isError ? (
        <p role="alert" className="mt-1 text-[11px] text-bad">
          {originalFailure(original.error)}
        </p>
      ) : null}
      <blockquote className="mt-1.5 border-l-2 border-[#444] bg-[#0b0b0b] px-2.5 py-1.5 leading-relaxed text-[#e5e5e5]">
        {constraint.clause_text}
      </blockquote>
      <p className="mt-1 text-[10.5px] text-dim">
        <UsedBy uses={constraint.used_by ?? []} />
      </p>
      {constraint.needs_review ? (
        <div className="mt-1.5 flex flex-wrap items-center gap-2">
          <StatusDot tone="need">APRON is not sure it read this right</StatusDot>
          <Link
            to="/review"
            search={constraint.review_item_id == null ? {} : { id: constraint.review_item_id }}
            className={buttonClass("need", "sm")}
          >
            Review this term
          </Link>
        </div>
      ) : null}
    </li>
  );
}

/** No terms yet: still being read (the file's live step), or nothing was found in it. */
function NoTerms({ contract, onUpload }: { contract: Contract; onUpload: () => void }): ReactElement {
  const document = useQuery({
    queryKey: ["documents", "detail", contract.document_id],
    queryFn: async () => {
      const { data } = await apiClient.GET("/documents/{document_id}", {
        params: { path: { document_id: contract.document_id ?? "" } },
      });
      if (data === undefined) throw new Error("No document returned");
      return data;
    },
    enabled: contract.document_id !== null,
    refetchInterval: (query) => (query.state.data !== undefined && isInFlight(query.state.data) ? DOCUMENTS_POLL_MS : false),
  });
  const reading = document.data !== undefined && documentGroup(document.data, undefined) === "working";
  const now = useNow(reading);
  // Poll the contract too while its file is read, so the terms appear on their own.
  useQuery({ ...contractQuery(contract.id), enabled: reading, refetchInterval: reading ? DOCUMENTS_POLL_MS : false });

  if (reading) {
    const status = rowStatus({
      document: document.data,
      run: undefined,
      supplierName: contract.supplier_name ?? undefined,
      now,
    });
    return (
      <div className="mt-3">
        <StatusDot tone={status.tone}>{status.text}</StatusDot>
        {status.track === null ? null : (
          <StepTrack steps={status.track} label="Reading the contract" className="mt-1.5 w-full" />
        )}
        <p className="mt-2.5 text-mut">Terms appear here as APRON reads them. You can leave; it keeps going.</p>
        <Link
          to="/documents"
          search={{ selected: document.data.id }}
          className={`mt-2 ${buttonClass("secondary", "sm")}`}
        >
          Open in Documents
        </Link>
      </div>
    );
  }
  return (
    <EmptyState
      title="No terms read from this contract."
      reason="The file may be a scan APRON could not read. Open it to check, or upload a clearer copy."
      actions={
        <>
          {contract.document_id === null ? null : (
            <Link
              to="/documents"
              search={{ selected: contract.document_id }}
              className={buttonClass("secondary", "sm")}
            >
              Open document
            </Link>
          )}
          <button type="button" className={buttonClass("secondary", "sm")} onClick={onUpload}>
            Upload again
          </button>
        </>
      }
    />
  );
}

/**
 * One contract beside the list: dates and expiry, a missed renewal notice, a short grid of its
 * terms, then every term quoted as written with its clause, page and what uses it.
 */
export function ContractRecord({ contractId, onUpload }: { contractId: string; onUpload: () => void }): ReactElement {
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const query = useQuery({
    ...contractQuery(contractId),
    // The list already holds the contract, so a selection shows at once.
    placeholderData: () =>
      queryClient.getQueryData(contractsQuery.queryKey)?.find((contract) => contract.id === contractId),
  });

  if (query.isPending) {
    return (
      <div role="status" aria-label="Loading contract" className="px-[22px] py-[18px]">
        <Skeleton className="h-4 w-56 max-w-full" />
        <Skeleton className="mt-2 h-2.5 w-64 max-w-full" />
        <Skeleton className="mt-4 h-24 w-full" />
      </div>
    );
  }
  if (query.data === undefined) {
    return (
      <div className="px-[22px] py-[18px]">
        {isNotFoundError(query.error) ? (
          <EmptyState
            title="This contract is not in your workspace."
            reason="The link may be old, or the contract was removed."
            actions={
              <Link to="/contracts" className={buttonClass("secondary", "sm")}>
                Back to contracts
              </Link>
            }
          />
        ) : (
          <ErrorState
            message={`Couldn't load this contract: ${failureReason(query.error)}.`}
            onRetry={() => void query.refetch()}
          />
        )}
      </div>
    );
  }

  const contract = query.data;
  const supplierName = contract.supplier_name ?? "this supplier";
  const byKind = new Map(contract.constraints.map((constraint) => [constraint.kind, constraint]));

  return (
    <article aria-labelledby="contract-heading" className="px-[22px] py-[18px] text-xs">
      {query.isError ? (
        <ErrorState
          message={refreshFailed("this contract", query.error, query.dataUpdatedAt, timezone)}
          onRetry={() => void query.refetch()}
        />
      ) : null}
      <p className="mb-1 hidden text-[11px] text-dim md:block">Contracts</p>
      <div className="flex items-end justify-between gap-4">
        <div className="min-w-0">
          <h2 id="contract-heading" className="text-base font-semibold tracking-tight">
            <span className={contract.reference === null ? undefined : "font-mono"}>{contractName(contract)}</span>
            {contract.reference === null || contract.supplier_name === null ? null : (
              <>
                {" · "}
                <Link
                  to="/suppliers/$id"
                  params={{ id: contract.supplier_id }}
                  search={{}}
                  className="underline decoration-[#555] underline-offset-2"
                >
                  {contract.supplier_name}
                </Link>
              </>
            )}
          </h2>
          <p className="mt-0.5 text-mut">{dateLine(contract)}</p>
        </div>
        {contract.document_id === null ? null : (
          <Link
            to="/documents"
            search={{ selected: contract.document_id }}
            className={`shrink-0 ${buttonClass("secondary", "sm")}`}
          >
            Open document
          </Link>
        )}
      </div>

      {contract.renewal_notice_missed ? (
        <p role="note" className="mt-2.5 border-l-2 border-bad bg-[#0e0606] px-2.5 py-1.5 text-mut">
          <b className="font-medium text-fg">Renewal notice window missed.</b> {renewalSentence(contract)}
        </p>
      ) : null}

      {contract.constraints.length === 0 ? (
        <NoTerms contract={contract} onUpload={onUpload} />
      ) : (
        <>
          <dl className="mt-3.5 grid grid-cols-1 gap-px overflow-hidden rounded-[9px] border border-line bg-line sm:grid-cols-2">
            {GRID.map(({ kind, label }) => {
              const constraint = byKind.get(kind);
              return (
                <div key={kind} className="bg-bg px-3 py-2">
                  <dt className="text-[10.5px] text-dim">{label}</dt>
                  <dd className={constraint === undefined ? "text-dim" : undefined}>
                    {constraint === undefined ? "None stated" : termSummary(constraint, supplierName)}
                  </dd>
                </div>
              );
            })}
          </dl>

          <section aria-label="Terms APRON checks" className="mt-[18px]">
            <h3 className="flex items-baseline justify-between gap-3 border-b border-line pb-1.5 text-[12.5px] font-semibold">
              Terms APRON checks
              <span className="text-[11px] font-normal text-dim">
                quoted as written · {contract.constraints.length}
              </span>
            </h3>
            <ul>
              {contract.constraints.map((constraint) => (
                <Term key={constraint.id} constraint={constraint} documentId={contract.document_id} />
              ))}
            </ul>
            <p className="mt-2 text-[11.5px] text-mut">To correct a term, answer its question in Check.</p>
          </section>
        </>
      )}
    </article>
  );
}
