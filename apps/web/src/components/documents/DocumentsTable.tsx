import { queryOptions, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useEffect, useMemo, useRef } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { buttonClass } from "@/components/ui/button";
import { StatusDot, StepTrack, type StepState } from "@/components/ui/status";
import { useNow } from "@/components/ui/StepTimeline";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import {
  KIND_LABEL,
  TABS,
  ageLabel,
  documentGroup,
  isInFlight,
  reviewHref,
  rowStatus,
  tabOf,
  type Document,
  type ImportRun,
  type RowStatus,
  type Tab,
} from "@/lib/documentPipeline";
import { documentCountsQuery, openReviewQuery } from "@/lib/journeyQueries";
import { useTenantTimezone } from "@/lib/tenantTime";

type Schemas = components["schemas"];
type DocumentKind = Schemas["DocumentKind"];
type DocumentSource = Schemas["DocumentSource"];
type DocumentStatus = Schemas["DocumentStatus"];
type Counts = Schemas["DocumentCounts"];

export const DOCUMENTS_POLL_MS = 3000;
// Idle background refetch so new inbound emails appear without a reload (#602).
export const DOCUMENTS_IDLE_POLL_MS = 30_000;
const PAGE_SIZE = 50;

/** Poll the list fast while any loaded row is still moving through the pipeline (#602). */
export function documentsRefetchInterval(documents: readonly Document[]): number {
  return documents.some(isInFlight) ? DOCUMENTS_POLL_MS : DOCUMENTS_IDLE_POLL_MS;
}

/** Every import run, newest first; polls while one is queued or running. Shared by the list and the detail pane. */
export const importsQuery = queryOptions({
  queryKey: ["imports"],
  queryFn: async (): Promise<ImportRun[]> => {
    const { data } = await apiClient.GET("/imports", {});
    if (data === undefined) throw new Error("No imports returned");
    return data;
  },
  refetchInterval: (query) =>
    query.state.data?.some((run) => run.status === "queued" || run.status === "running") ? DOCUMENTS_POLL_MS : false,
});

export const documentSuppliersQuery = queryOptions({
  queryKey: ["suppliers", "documents"],
  queryFn: async (): Promise<Schemas["SupplierOut"][]> => {
    const { data } = await apiClient.GET("/suppliers", { params: { query: { limit: 200 } } });
    return data?.items ?? [];
  },
});

// Same key and shape as the email setup screen, so both read one cache entry.
export const ingestAddressQuery = queryOptions({
  queryKey: ["ingest-address"],
  queryFn: async () => {
    const { data } = await apiClient.GET("/ingest/address");
    return data ?? null;
  },
  retry: false,
});

/** The newest import run per document (the API lists newest first). */
export function latestRuns(runs: readonly ImportRun[] | undefined): Map<string, ImportRun> {
  const latest = new Map<string, ImportRun>();
  for (const run of runs ?? []) if (!latest.has(run.document_id)) latest.set(run.document_id, run);
  return latest;
}

export const KINDS: readonly DocumentKind[] = [
  "quote",
  "po",
  "invoice",
  "contract",
  "item_list",
  "email",
  "other",
  "unknown",
];
export const STATUSES: readonly DocumentStatus[] = [
  "received",
  "parsed",
  "classified",
  "extracted",
  "review",
  "quarantined",
  "failed",
];
export const SOURCES: readonly DocumentSource[] = ["upload", "email", "gmail", "graph", "csv"];
export const TAB_IDS: readonly Tab[] = ["needs_you", "working", "done"];

const STATUS_LABEL: Record<DocumentStatus, string> = {
  received: "Received",
  parsed: "Text read",
  classified: "Identified",
  extracted: "Read",
  review: "Needs a look",
  quarantined: "Held for safety",
  failed: "Couldn't read",
};
const SOURCE_LABEL: Record<DocumentSource, string> = {
  upload: "Uploaded",
  email: "Forwarded email",
  gmail: "Gmail mailbox",
  graph: "Outlook mailbox",
  csv: "CSV import",
};

/** A select's value back as one of `options`, or undefined for "all". */
export function pick<T extends string>(options: readonly T[], value: unknown): T | undefined {
  return options.find((option) => option === value);
}

/** The /documents URL state: filters, the tab, and the selected or linked document. */
export type DocumentsSearch = {
  kind?: DocumentKind | undefined;
  status?: DocumentStatus | undefined;
  source?: DocumentSource | undefined;
  supplier_id?: string | undefined;
  group?: Tab | undefined;
  selected?: string | undefined;
  /** A document id to mark, from a review, approval or activity link (#589). */
  highlight?: string | undefined;
};

const TAB_LIST: ReadonlyArray<{ id: Tab | undefined; label: string; count: (counts: Counts) => number; tone: string }> =
  [
    { id: undefined, label: "All", count: (counts) => counts.total, tone: "text-dim" },
    {
      id: "needs_you",
      label: "Needs you",
      count: (counts) => counts.needs_you + counts.held + counts.failed,
      tone: "text-need",
    },
    { id: "working", label: "Working", count: (counts) => counts.working, tone: "text-work" },
    { id: "done", label: "Done", count: (counts) => counts.done, tone: "text-dim" },
  ];

const SECTION_LABEL: Record<Tab, string> = { needs_you: "Needs you", working: "Working", done: "Done" };

const EMPTY_TAB: Record<Tab, string> = {
  needs_you: "Nothing needs you.",
  working: "Nothing is being read right now.",
  done: "Nothing has finished yet.",
};

type Row = { document: Document; tab: Tab; status: RowStatus };

export type DocumentsTableProps = {
  search: DocumentsSearch;
  onSearchChange: (patch: Partial<DocumentsSearch>) => void;
};

/**
 * The inbox: All, Needs you, Working and Done tabs with counts, one Filter control, and rows
 * that say in words what is happening, with the button a person needs. Under All, rows are
 * grouped into those three sections.
 */
export function DocumentsTable({ search, onSearchChange }: DocumentsTableProps): ReactElement {
  const timezone = useTenantTimezone();
  const filters = {
    ...(search.kind === undefined ? {} : { kind: search.kind }),
    ...(search.source === undefined ? {} : { source: search.source }),
    ...(search.supplier_id === undefined ? {} : { supplier_id: search.supplier_id }),
  };
  const filtered = Object.keys(filters).length > 0;
  const list = useInfiniteQuery({
    queryKey: ["documents", "list", { ...filters, status: search.status ?? "all", group: search.group ?? "all" }],
    initialPageParam: 0,
    queryFn: async ({ pageParam }): Promise<Schemas["DocumentPage"]> => {
      const { data } = await apiClient.GET("/documents", {
        params: {
          query: {
            limit: PAGE_SIZE,
            offset: pageParam,
            ...filters,
            ...(search.status === undefined ? {} : { status: search.status }),
            ...(search.group === undefined ? {} : { group: [...TABS[search.group]] }),
          },
        },
      });
      if (data === undefined) throw new Error("No documents returned");
      return data;
    },
    getNextPageParam: (lastPage) => {
      const next = lastPage.offset + lastPage.items.length;
      return next < lastPage.total ? next : undefined;
    },
    refetchInterval: (query) => documentsRefetchInterval(query.state.data?.pages.flatMap((page) => page.items) ?? []),
    refetchOnWindowFocus: true,
  });
  // The sidebar's counts cover everything; a filtered view counts its own.
  const allCounts = useQuery({ ...documentCountsQuery, enabled: !filtered });
  const filteredCounts = useQuery({
    queryKey: ["documents", "counts", filters],
    queryFn: async (): Promise<Counts> => {
      const { data } = await apiClient.GET("/documents/counts", { params: { query: filters } });
      if (data === undefined) throw new Error("No document counts returned");
      return data;
    },
    enabled: filtered,
    refetchInterval: (query) => ((query.state.data?.working ?? 0) > 0 ? 5_000 : 30_000),
  });
  const counts = filtered ? filteredCounts.data : allCounts.data;
  const imports = useQuery(importsQuery);
  const suppliers = useQuery(documentSuppliersQuery);
  const openReview = useQuery(openReviewQuery);

  const documents = useMemo(() => list.data?.pages.flatMap((page) => page.items) ?? [], [list.data]);
  const runs = useMemo(() => latestRuns(imports.data), [imports.data]);
  const names = useMemo(
    () => new Map((suppliers.data ?? []).map((supplier) => [supplier.id, supplier.name])),
    [suppliers.data],
  );
  const tick = useNow(documents.some((document) => documentGroup(document, runs.get(document.id)?.status) === "working"));
  // Ages refresh with each poll even while nothing is running.
  const now = Math.max(tick, list.dataUpdatedAt);

  const rows: Row[] = documents.map((document) => {
    const run = runs.get(document.id);
    const supplierName = document.supplier_id === null ? undefined : names.get(document.supplier_id);
    return {
      document,
      tab: tabOf(documentGroup(document, run?.status)),
      status: rowStatus({ document, run, supplierName, now }),
    };
  });
  const sections =
    search.group === undefined
      ? TAB_IDS.map((tab) => ({ tab, rows: rows.filter((row) => row.tab === tab) })).filter(
          (section) => section.rows.length > 0,
        )
      : [{ tab: search.group, rows }];
  const selected = search.selected ?? search.highlight;
  const noFilters = !filtered && search.status === undefined;

  return (
    <section aria-label="Documents list" className="min-w-0">
      <div className="relative flex flex-wrap items-center gap-1 border-b border-line px-3 py-2.5">
        {TAB_LIST.map((tab) => {
          const active = search.group === tab.id;
          const count = counts === undefined ? undefined : tab.count(counts);
          return (
            <button
              key={tab.label}
              type="button"
              aria-pressed={active}
              className={`rounded-md px-2.5 py-1 text-[11.5px] transition-colors duration-150 ${active ? "bg-[#1a1a1a] text-fg" : "text-mut hover:text-fg"}`}
              onClick={() => {
                onSearchChange({ group: tab.id });
              }}
            >
              {tab.label}
              {count === undefined ? null : (
                <span className={`ml-1 font-mono text-[10.5px] ${count > 0 ? tab.tone : "text-dim"}`}>{count}</span>
              )}
            </button>
          );
        })}
        <Filters search={search} suppliers={suppliers.data ?? []} onSearchChange={onSearchChange} />
      </div>

      {list.isError ? (
        <div className="px-4">
          <ErrorState
            message="Documents did not load."
            stale={documents.length > 0}
            onRetry={() => {
              void list.refetch();
            }}
          />
        </div>
      ) : null}

      {list.isPending ? (
        <div className="px-4 pb-2">
          <SkeletonRows rows={6} columns={2} label="Loading documents" />
        </div>
      ) : documents.length === 0 && !list.isError ? (
        <div className="px-4 pb-6">
          {!noFilters ? (
            <EmptyState
              title="No documents match these filters."
              actions={
                <button
                  type="button"
                  className={buttonClass("secondary", "sm")}
                  onClick={() => {
                    onSearchChange({ kind: undefined, status: undefined, source: undefined, supplier_id: undefined });
                  }}
                >
                  Clear filters
                </button>
              }
            />
          ) : search.group === undefined ? (
            <EmptyState
              title="No documents yet."
              reason="Drop a quote, purchase order, invoice, contract or item list above, or forward supplier mail to APRON. Each file shows here with every step APRON takes."
            />
          ) : (
            <EmptyState title={EMPTY_TAB[search.group]} />
          )}
        </div>
      ) : (
        // Focusable and labelled, like every table container (tableScroll.test.ts).
        <div className="overflow-x-auto" tabIndex={0} aria-label="Documents">
          <table data-testid="documents-table" className="w-full table-fixed border-collapse text-xs">
            <colgroup>
              <col />
              <col className="w-28" />
            </colgroup>
            {sections.map((section) => (
              <tbody key={section.tab}>
                {search.group === undefined ? (
                  <tr>
                    <th
                      colSpan={2}
                      scope="colgroup"
                      className="px-4 pb-1.5 pt-3 text-left text-[10px] font-normal uppercase tracking-[0.09em] text-dim"
                    >
                      <span className="flex justify-between">
                        <span>{SECTION_LABEL[section.tab]}</span>
                        <span>
                          {counts !== undefined && search.status === undefined
                            ? sectionCount(section.tab, counts)
                            : section.rows.length}
                        </span>
                      </span>
                    </th>
                  </tr>
                ) : null}
                {section.rows.map(({ document, status }) => (
                  <DocumentRow
                    key={document.id}
                    document={document}
                    status={status}
                    selected={document.id === selected}
                    age={ageLabel(document.created_at, now, timezone)}
                    reviewLink={reviewHref(document, openReview.data ?? [])}
                    onSelect={() => {
                      onSearchChange({ selected: document.id });
                    }}
                  />
                ))}
              </tbody>
            ))}
          </table>
        </div>
      )}

      {list.hasNextPage ? (
        <div className="px-4 py-3">
          <button
            type="button"
            className={buttonClass("secondary", "sm")}
            disabled={list.isFetchingNextPage}
            onClick={() => void list.fetchNextPage()}
          >
            {list.isFetchingNextPage ? "Loading more" : "More documents"}
          </button>
        </div>
      ) : null}
    </section>
  );
}

function sectionCount(tab: Tab, counts: Counts): number {
  return TABS[tab].reduce((sum, group) => sum + counts[group], 0);
}

function trackLabel(track: readonly StepState[]): string {
  const done = track.filter((state) => state === "done" || state === "skipped").length;
  return `${done.toString()} of ${track.length.toString()} steps done`;
}

function DocumentRow({
  document,
  status,
  selected,
  age,
  reviewLink,
  onSelect,
}: {
  document: Document;
  status: RowStatus;
  selected: boolean;
  age: string;
  reviewLink: string;
  onSelect: () => void;
}): ReactElement {
  const name = document.display_name ?? document.filename ?? "Unnamed document";
  return (
    <tr
      data-testid="document-row"
      data-document-id={document.id}
      aria-current={selected ? "true" : undefined}
      className={`animate-rise border-b border-[#161616] align-top transition-colors duration-150 ${selected ? "bg-[#111]" : "hover:bg-sur"}`}
    >
      <td className={`min-w-0 py-2 pl-4 pr-2 ${selected ? "shadow-[inset_2px_0_0_var(--color-work)]" : ""}`}>
        <button type="button" className="block w-full min-w-0 text-left" onClick={onSelect}>
          <span className="block truncate text-[13px] text-fg">{name}</span>
          {/* An email reads as its subject (#605); its file name stays visible. */}
          {document.filename !== null && document.filename !== name ? (
            <span className="block truncate font-mono text-[10px] text-dim">{document.filename}</span>
          ) : null}
          <span className="mt-0.5 flex min-w-0 items-center gap-2 text-[11px]">
            <StatusDot tone={status.tone} className="shrink-0">
              {status.text}
            </StatusDot>
            {status.detail === null ? null : <span className="truncate text-dim">{status.detail}</span>}
          </span>
        </button>
        {status.track === null ? null : (
          <StepTrack steps={status.track} label={trackLabel(status.track)} className="mt-1.5 w-full" />
        )}
      </td>
      <td className="py-2 pr-4 text-right text-[11px] text-dim">
        <span className="block whitespace-nowrap">{age}</span>
        {status.action === "map" ? (
          <Link to="/documents/$id/map" params={{ id: document.id }} className={`mt-1.5 ${buttonClass("need", "sm")}`}>
            Map columns
          </Link>
        ) : status.action === "review" ? (
          <a href={reviewLink} className={`mt-1.5 ${buttonClass(status.tone === "need" ? "need" : "secondary", "sm")}`}>
            {document.status === "quarantined" ? "Review sender" : "Review"}
          </a>
        ) : null}
      </td>
    </tr>
  );
}

function Filters({
  search,
  suppliers,
  onSearchChange,
}: {
  search: DocumentsSearch;
  suppliers: readonly Schemas["SupplierOut"][];
  onSearchChange: (patch: Partial<DocumentsSearch>) => void;
}): ReactElement {
  const active = [search.kind, search.status, search.source, search.supplier_id].filter(
    (value) => value !== undefined,
  ).length;
  const selectClass = "rounded-md border border-line bg-bg px-2 py-1 text-xs text-fg";
  // The panel floats over the list, so a click elsewhere or Escape closes it.
  const panel = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    function close(event: Event): void {
      const details = panel.current;
      if (details === null || !details.open) return;
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !details.contains(event.target as Node)) {
        details.open = false;
      }
    }
    document.addEventListener("pointerdown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("pointerdown", close);
      document.removeEventListener("keydown", close);
    };
  }, []);
  return (
    <details ref={panel} className="ml-auto">
      <summary className="cursor-pointer list-none rounded-md px-2.5 py-1 text-[11.5px] text-mut hover:text-fg [&::-webkit-details-marker]:hidden">
        Filter{active > 0 ? ` · ${active.toString()}` : ""} ▾
      </summary>
      <div className="absolute inset-x-3 top-full z-20 mt-1 grid gap-2 rounded-md border border-line bg-bg p-3 text-[11px] text-mut sm:left-auto sm:w-64">
        <label className="grid gap-1">
          Type
          <select
            aria-label="Type filter"
            className={selectClass}
            value={search.kind ?? ""}
            onChange={(event) => {
              onSearchChange({ kind: pick(KINDS, event.currentTarget.value) });
            }}
          >
            <option value="">All types</option>
            {KINDS.map((kind) => (
              <option key={kind} value={kind}>
                {KIND_LABEL[kind]}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          Status
          <select
            aria-label="Status filter"
            className={selectClass}
            value={search.status ?? ""}
            onChange={(event) => {
              onSearchChange({ status: pick(STATUSES, event.currentTarget.value) });
            }}
          >
            <option value="">All statuses</option>
            {STATUSES.map((status) => (
              <option key={status} value={status}>
                {STATUS_LABEL[status]}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          Source
          <select
            aria-label="Source filter"
            className={selectClass}
            value={search.source ?? ""}
            onChange={(event) => {
              onSearchChange({ source: pick(SOURCES, event.currentTarget.value) });
            }}
          >
            <option value="">All sources</option>
            {SOURCES.map((source) => (
              <option key={source} value={source}>
                {SOURCE_LABEL[source]}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          Supplier
          <select
            aria-label="Supplier filter"
            className={selectClass}
            value={search.supplier_id ?? ""}
            onChange={(event) => {
              const value = event.currentTarget.value;
              onSearchChange({ supplier_id: value === "" ? undefined : value });
            }}
          >
            <option value="">All suppliers</option>
            {suppliers.map((supplier) => (
              <option key={supplier.id} value={supplier.id}>
                {supplier.name}
              </option>
            ))}
          </select>
        </label>
        {active > 0 ? (
          <button
            type="button"
            className={`justify-self-start ${buttonClass("ghost", "sm")}`}
            onClick={() => {
              onSearchChange({ kind: undefined, status: undefined, source: undefined, supplier_id: undefined });
            }}
          >
            Clear filters
          </button>
        ) : null}
      </div>
    </details>
  );
}
