import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Fragment, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import { buttonClass } from "@/components/ui/button";
import { FilterTabs } from "@/components/ui/FilterTabs";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { formatMoney, formatNumber } from "@/lib/format";
import { failureReason, refreshFailed } from "@/lib/staleNote";
import { useTenantTimezone } from "@/lib/tenantTime";

import { plural, supplierOverviewQuery, type SupplierRow } from "./queries";

export type SupplierFilter = "not_cited" | "below_minimum";

/** The Suppliers URL state; the names are unique across routes because the router shares one search type. */
export type SuppliersSearch = {
  suppliers_q?: string | undefined;
  suppliers_filter?: SupplierFilter | undefined;
};

export function validateSuppliersSearch(search: Record<string, unknown>): SuppliersSearch {
  const q = search.suppliers_q;
  const filter = search.suppliers_filter;
  return {
    suppliers_q: typeof q === "string" && q !== "" ? q : undefined,
    suppliers_filter: filter === "not_cited" || filter === "below_minimum" ? filter : undefined,
  };
}

const FILTERS: Record<SupplierFilter, (row: SupplierRow) => boolean> = {
  not_cited: (row) => row.do_not_cite,
  below_minimum: (row) => row.below_minimum,
};

const FILTER_EMPTY: Record<SupplierFilter, (minimum: number) => string> = {
  not_cited: () => "No supplier is marked Do not cite.",
  below_minimum: (minimum) => `No supplier scores below your ${minimum.toString()} minimum.`,
};

// Folded suppliers show this many rows before "N more".
const FOLDED_PREVIEW = 2;

/** Nothing bought from them and nothing priced: these fold under "No spend yet". */
function isIdle(row: SupplierRow): boolean {
  return Object.keys(row.spend_12m).length === 0 && row.item_count === 0;
}

/** Spend in the base currency without its code; another currency keeps its code. */
function spendText(row: SupplierRow, base: string): string | null {
  const own = row.spend_12m[base];
  if (own !== undefined) return formatMoney(own);
  const [other] = Object.entries(row.spend_12m);
  return other === undefined ? null : formatMoney(other[1], other[0]);
}

function LockIcon(): ReactElement {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="inline size-3 fill-none stroke-current align-[-2px]"
      strokeWidth={1.7}
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M6 11h12v9H6z" />
      <path d="M8.5 11V8a3.5 3.5 0 0 1 7 0v3" />
    </svg>
  );
}

function meta(row: SupplierRow, minimum: number): ReactNode[] {
  const parts: ReactNode[] = [];
  if (row.contract_reference !== null) parts.push(row.contract_reference);
  else if (row.contract_count > 0) parts.push(plural(row.contract_count, "contract"));
  else if (Object.keys(row.spend_12m).length > 0) parts.push("no contract");
  parts.push(plural(row.item_count, "item"));
  if (row.do_not_cite)
    parts.push(
      <>
        <LockIcon /> not cited
      </>,
    );
  if (row.below_minimum)
    parts.push(<span className="text-bad">score below your {minimum} minimum</span>);
  return parts;
}

/**
 * The Suppliers list: biggest 12-month spend first with each score, All, Not cited and Below
 * minimum tabs, and the suppliers nothing was bought from folded under "No spend yet".
 */
export function SupplierList({
  search,
  onSearchChange,
  selectedId,
}: {
  search: SuppliersSearch;
  onSearchChange: (patch: Partial<SuppliersSearch>) => void;
  selectedId: string | undefined;
}): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery(supplierOverviewQuery);
  const [unfolded, setUnfolded] = useState(false);

  const all = query.data?.items ?? [];
  const minimum = query.data?.score_minimum ?? 0;
  const filter = search.suppliers_filter;
  const term = (search.suppliers_q ?? "").trim().toLowerCase();
  const inTab = filter === undefined ? all : all.filter(FILTERS[filter]);
  const rows = term === "" ? inTab : inTab.filter((row) => row.name.toLowerCase().includes(term));
  const active = rows.filter((row) => !isIdle(row));
  const idle = rows.filter(isIdle);
  // A search, or a link to a folded supplier, opens the fold.
  const open =
    unfolded ||
    term !== "" ||
    idle.findIndex((row) => row.id === selectedId) >= FOLDED_PREVIEW;
  const shownIdle = open ? idle : idle.slice(0, FOLDED_PREVIEW);
  const base = query.data?.base_currency ?? "";

  function row(supplier: SupplierRow): ReactElement {
    const selected = supplier.id === selectedId;
    const spend = spendText(supplier, base);
    return (
      <tr
        key={supplier.id}
        data-testid="supplier-row"
        aria-current={selected ? "true" : undefined}
        className={`border-b border-[#161616] align-top transition-colors duration-150 ${selected ? "bg-[#111]" : "hover:bg-sur"}`}
      >
        <td className={`min-w-0 py-2 pl-4 pr-2 ${selected ? "shadow-[inset_2px_0_0_var(--color-fg)]" : ""}`}>
          <Link
            to="/suppliers/$id"
            params={{ id: supplier.id }}
            search={search}
            className="block min-w-0"
          >
            <span className="block truncate text-[13px] font-medium text-fg">{supplier.name}</span>
            <span className="mt-0.5 block text-[11px] text-dim">
              {meta(supplier, minimum).map((part, index) => (
                // Parts are positional and never reorder.
                <Fragment key={index}>
                  {index > 0 ? " · " : null}
                  {part}
                </Fragment>
              ))}
            </span>
          </Link>
        </td>
        <td className="whitespace-nowrap py-2 pr-2 text-right font-mono text-xs">
          {spend === null ? <span className="text-dim">none</span> : spend}
        </td>
        <td className="py-2 pr-4 text-right font-mono text-xs">
          {supplier.score === null ? (
            <span className="text-dim">none</span>
          ) : (
            <span className={supplier.below_minimum ? "text-bad" : undefined}>{formatNumber(supplier.score)}</span>
          )}
        </td>
      </tr>
    );
  }

  return (
    <section aria-label="Suppliers list" className="min-w-0">
      <div className="border-b border-line px-3 py-2.5">
        <FilterTabs
          tabs={[
            { id: undefined, label: "All", count: query.data === undefined ? undefined : all.length },
            {
              id: "not_cited",
              label: "Not cited",
              count: query.data === undefined ? undefined : all.filter(FILTERS.not_cited).length,
            },
            {
              id: "below_minimum",
              label: "Below minimum",
              count: query.data === undefined ? undefined : all.filter(FILTERS.below_minimum).length,
              tone: "bad",
            },
          ]}
          active={filter}
          onChange={(next) => {
            onSearchChange({ suppliers_filter: next });
          }}
        />
      </div>

      {query.isError ? (
        <div className="px-4">
          {query.data === undefined ? (
            <ErrorState
              message={`Couldn't load suppliers: ${failureReason(query.error)}.`}
              onRetry={() => void query.refetch()}
            />
          ) : (
            <ErrorState
              message={refreshFailed("suppliers", query.error, query.dataUpdatedAt, timezone)}
              onRetry={() => void query.refetch()}
            />
          )}
        </div>
      ) : null}

      {query.data !== undefined && rows.length === 0 ? (
        <div className="px-4 pb-6">
          {all.length === 0 ? (
            <EmptyState
              title="No suppliers yet."
              reason="A supplier appears when APRON reads a quote, invoice or contract from them."
              actions={
                <>
                  <Link to="/documents" className={buttonClass("primary", "sm")}>
                    Add documents
                  </Link>
                  <Link to="/setup/email" className={buttonClass("secondary", "sm")}>
                    Forward an email
                  </Link>
                </>
              }
            />
          ) : term !== "" ? (
            <EmptyState
              title={`No supplier is named like "${search.suppliers_q ?? ""}".`}
              reason={`${plural(inTab.length, "supplier")} ${inTab.length === 1 ? "is" : "are"} hidden by this search.`}
              actions={
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={() => {
                    onSearchChange({ suppliers_q: undefined });
                  }}
                >
                  Clear search
                </button>
              }
            />
          ) : filter !== undefined ? (
            <EmptyState
              title={FILTER_EMPTY[filter](minimum)}
              reason={`${plural(all.length, "supplier")} ${all.length === 1 ? "is" : "are"} hidden by this filter.`}
              actions={
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={() => {
                    onSearchChange({ suppliers_filter: undefined });
                  }}
                >
                  Show all
                </button>
              }
            />
          ) : null}
        </div>
      ) : query.data === undefined && !query.isPending ? null : (
        // Focusable and labelled, like every table container (tableScroll.test.ts).
        <div className="overflow-x-auto" tabIndex={0} aria-label="Suppliers">
          <table className="w-full table-fixed border-collapse text-xs">
            <colgroup>
              <col />
              <col className="w-28" />
              <col className="w-14" />
            </colgroup>
            <thead>
              <tr className="border-b border-line text-[10.5px] text-dim">
                <th className="py-1.5 pl-4 pr-2 text-left font-normal">Supplier</th>
                <th className="py-1.5 pr-2 text-right font-normal">Spend, 12 mo</th>
                <th className="py-1.5 pr-4 text-right font-normal">Score</th>
              </tr>
            </thead>
            <tbody>{active.map(row)}</tbody>
            {idle.length > 0 ? (
              <tbody>
                <tr>
                  <th
                    colSpan={3}
                    scope="colgroup"
                    className="px-4 pb-1.5 pt-3 text-left text-[10px] font-normal uppercase tracking-[0.09em] text-dim"
                  >
                    <span className="flex justify-between">
                      <span>No spend yet</span>
                      <span>{idle.length}</span>
                    </span>
                  </th>
                </tr>
                {shownIdle.map(row)}
                {shownIdle.length < idle.length ? (
                  <tr>
                    <td colSpan={3} className="px-4 py-2">
                      <button
                        type="button"
                        aria-expanded={false}
                        className="text-xs text-mut underline underline-offset-2 hover:text-fg"
                        onClick={() => {
                          setUnfolded(true);
                        }}
                      >
                        {(idle.length - shownIdle.length).toString()} more
                      </button>
                    </td>
                  </tr>
                ) : null}
              </tbody>
            ) : null}
          </table>
          {query.isPending ? (
            <div className="px-4">
              <SkeletonRows rows={6} columns={2} label="Loading suppliers" />
            </div>
          ) : null}
        </div>
      )}
    </section>
  );
}
