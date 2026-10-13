import { queryOptions, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { buttonClass } from "@/components/ui/button";
import { FilterTabs } from "@/components/ui/FilterTabs";
import { StatusDot } from "@/components/ui/status";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

import { contractDay, termsToReview, type Contract } from "./terms";

export type ContractFilter = "expiring" | "review";

/** The Contracts URL state; the name is unique across routes because the router shares one search type. */
export type ContractsSearch = { contracts_filter?: ContractFilter | undefined };

export function validateContractsSearch(search: Record<string, unknown>): ContractsSearch {
  const filter = search.contracts_filter;
  return { contracts_filter: filter === "expiring" || filter === "review" ? filter : undefined };
}

export const contractsQuery = queryOptions({
  queryKey: ["contracts"],
  queryFn: async (): Promise<Contract[]> => {
    const { data } = await apiClient.GET("/contracts", { params: { query: { limit: 200, offset: 0 } } });
    if (data === undefined) throw new Error("No contracts returned");
    return data.items;
  },
});

const FILTERS: Record<ContractFilter, (contract: Contract) => boolean> = {
  // The window lives in app/rules/contract_dates.py (EXPIRY_WINDOW_DAYS), not here (#798).
  expiring: (contract) => contract.expiring_soon,
  review: (contract) => termsToReview(contract) > 0,
};

const FILTER_EMPTY: Record<ContractFilter, string> = {
  expiring: "No contract expires in the next 45 days.",
  review: "No term waits for review.",
};

function days(count: number): string {
  return count === 1 ? "1 day" : `${count.toString()} days`;
}

/** "Expires Nov 10, 2026 · 29 days", from the API's dates and day count. */
export function expiryLine(contract: Contract): string {
  if (contract.expiry_status === "auto_renewed" && contract.renewed_until !== null)
    return `Renewed to ${contractDay(contract.renewed_until)}`;
  if (contract.expires_at === null) return "No end date";
  const day = contractDay(contract.expires_at);
  if (contract.expiry_status === "expired") return `Expired ${day}`;
  return contract.days_to_expiry === null ? `Expires ${day}` : `Expires ${day} · ${days(contract.days_to_expiry)}`;
}

/** Soonest expiry first; contracts without an end date last. */
function byExpiry(a: Contract, b: Contract): number {
  return (a.days_to_expiry ?? Number.POSITIVE_INFINITY) - (b.days_to_expiry ?? Number.POSITIVE_INFINITY);
}

/** The Contracts list: each contract's expiry, a missed notice window and terms to review. */
export function ContractList({
  search,
  onSearchChange,
  selectedId,
  onUpload,
}: {
  search: ContractsSearch;
  onSearchChange: (patch: Partial<ContractsSearch>) => void;
  selectedId: string | undefined;
  onUpload: () => void;
}): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery(contractsQuery);
  const all = query.data ?? [];
  const filter = search.contracts_filter;
  const rows = (filter === undefined ? all : all.filter(FILTERS[filter])).slice().sort(byExpiry);
  const count = (keep: (contract: Contract) => boolean): number | undefined =>
    query.data === undefined ? undefined : all.filter(keep).length;

  return (
    <section aria-label="Contracts list" className="min-w-0">
      <div className="border-b border-line px-3 py-2.5">
        <FilterTabs
          tabs={[
            { id: undefined, label: "All", count: query.data?.length },
            { id: "expiring", label: "Expiring in 45 days", count: count(FILTERS.expiring) },
            { id: "review", label: "Terms to review", count: count(FILTERS.review), tone: "need" },
          ]}
          active={filter}
          onChange={(next) => {
            onSearchChange({ contracts_filter: next });
          }}
        />
      </div>

      {query.isError ? (
        <div className="px-4">
          <ErrorState
            message={
              query.data === undefined
                ? `Couldn't load contracts: ${failureReason(query.error)}.`
                : refreshFailed("contracts", query.error, query.dataUpdatedAt, timezone)
            }
            onRetry={() => void query.refetch()}
          />
        </div>
      ) : null}
      {query.isPending ? (
        <div className="px-4">
          <SkeletonRows rows={4} columns={2} label="Loading contracts" />
        </div>
      ) : null}

      {query.data !== undefined && rows.length === 0 ? (
        <div className="px-4 pb-6">
          {filter === undefined ? (
            <EmptyState
              title="No contracts yet."
              reason="Upload a supplier contract and APRON reads its prices, terms and renewal dates, then checks every ask against them."
              actions={
                <button type="button" className={buttonClass("primary", "sm")} onClick={onUpload}>
                  Upload contract
                </button>
              }
            />
          ) : (
            <EmptyState
              title={FILTER_EMPTY[filter]}
              reason={`${all.length === 1 ? "1 contract is" : `${all.length.toString()} contracts are`} hidden by this filter.`}
              actions={
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={() => {
                    onSearchChange({ contracts_filter: undefined });
                  }}
                >
                  Show all
                </button>
              }
            />
          )}
        </div>
      ) : null}

      {rows.length > 0 ? (
        <ul aria-label="Contracts">
          {rows.map((contract) => {
            const selected = contract.id === selectedId;
            const review = termsToReview(contract);
            return (
              <li
                key={contract.id}
                data-testid="contract-row"
                aria-current={selected ? "true" : undefined}
                className={`border-b border-[#161616] transition-colors duration-150 ${selected ? "bg-[#111] shadow-[inset_2px_0_0_var(--color-fg)]" : "hover:bg-sur"}`}
              >
                <Link
                  to="/contracts/$id"
                  params={{ id: contract.id }}
                  search={search}
                  className="block px-4 py-[9px] text-xs"
                >
                  <span className="block font-medium text-fg">
                    {contract.reference === null ? (
                      contract.label
                    ) : (
                      <>
                        <span className="font-mono">{contract.reference}</span>
                        {contract.supplier_name === null ? null : ` · ${contract.supplier_name}`}
                      </>
                    )}
                  </span>
                  <span className="block text-[11px] text-dim">{expiryLine(contract)}</span>
                  {contract.renewal_notice_missed || contract.expiry_status === "expired" || review > 0 ? (
                    <span className="mt-0.5 flex flex-wrap gap-x-2.5 text-[11px]">
                      {contract.expiry_status === "expired" ? <StatusDot tone="bad">expired</StatusDot> : null}
                      {contract.renewal_notice_missed ? (
                        <StatusDot tone="bad">notice window missed</StatusDot>
                      ) : null}
                      {review > 0 ? (
                        <StatusDot tone="need">
                          {review === 1 ? "1 term" : `${review.toString()} terms`} to review
                        </StatusDot>
                      ) : null}
                    </span>
                  ) : null}
                </Link>
              </li>
            );
          })}
        </ul>
      ) : null}
    </section>
  );
}
