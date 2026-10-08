import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";
import { useMemo, useState } from "react";

import type { components } from "@/api/types";
import { apiClient } from "@/lib/apiClient";
import { formatTenantDate, useTenantTimezone } from "@/lib/tenantTime";
import { ImportProgress } from "./ImportProgress";
import { PipelineStages } from "./PipelineStages";
import { StatusBadge } from "./StatusBadge";
import { UploadFile } from "@/components/UploadFile";

type Document = components["schemas"]["DocumentRead"];
type DocumentKind = components["schemas"]["DocumentKind"];
type DocumentSource = components["schemas"]["DocumentSource"];
type DocumentStatus = components["schemas"]["DocumentStatus"];
type DocumentPage = components["schemas"]["DocumentPage"];
type ImportRun = components["schemas"]["ImportRunRead"];
type Supplier = components["schemas"]["SupplierOut"];

const IN_FLIGHT_STATUSES: ReadonlySet<string> = new Set([
  "received",
  "parsed",
  "classified",
]);
const RUNNING_STAGE_STATUSES: ReadonlySet<string> = new Set([
  "running",
  "queued",
  "pending",
]);
export const DOCUMENTS_POLL_MS = 3000;
// Idle background refetch so new inbound emails appear without a reload (#602).
export const DOCUMENTS_IDLE_POLL_MS = 30_000;

function hasRunningStage(meta: Readonly<Record<string, unknown>>): boolean {
  const pipeline = meta.pipeline;
  if (typeof pipeline !== "object" || pipeline === null) return false;
  const entries: unknown[] = Array.isArray(pipeline)
    ? pipeline
    : Object.values(pipeline);
  return entries.some((entry) => {
    const status =
      typeof entry === "string"
        ? entry
        : typeof entry === "object" && entry !== null && "status" in entry
          ? entry.status
          : undefined;
    return typeof status === "string" && RUNNING_STAGE_STATUSES.has(status);
  });
}

/** Poll the list while any visible row is still moving through the pipeline (#602). */
export function documentsRefetchInterval(
  documents: readonly Document[],
): number {
  const inFlight = documents.some(
    (document) =>
      IN_FLIGHT_STATUSES.has(document.status) || hasRunningStage(document.meta),
  );
  return inFlight ? DOCUMENTS_POLL_MS : DOCUMENTS_IDLE_POLL_MS;
}

export type DocumentsSearch = {
  kind?: DocumentKind;
  status?: DocumentStatus;
  source?: DocumentSource;
  supplier_id?: string;
};

export type DocumentsSearchKey = keyof DocumentsSearch;

export type DocumentsTableProps = {
  search: DocumentsSearch;
  onSearchChange?: (key: DocumentsSearchKey, value: string) => void;
  onDocumentCreated?: (document: Document) => void;
  /** A document id to mark, from a review, approval or activity link (#589). */
  highlight?: string | undefined;
};

const PAGE_SIZE = 50;
const KINDS: ReadonlyArray<{ value: DocumentKind; label: string }> = [
  { value: "quote", label: "Quote" },
  { value: "invoice", label: "Invoice" },
  { value: "contract", label: "Contract" },
  { value: "po", label: "Purchase order" },
  { value: "email", label: "Email" },
  { value: "other", label: "Other" },
  { value: "unknown", label: "Unknown" },
];
const STATUSES: ReadonlyArray<{ value: DocumentStatus; label: string }> = [
  { value: "received", label: "Received" },
  { value: "parsed", label: "Parsed" },
  { value: "classified", label: "Classified" },
  { value: "extracted", label: "Extracted" },
  { value: "review", label: "Review" },
  { value: "quarantined", label: "Quarantined" },
  { value: "failed", label: "Failed" },
];
const SOURCES: ReadonlyArray<{ value: DocumentSource; label: string }> = [
  { value: "upload", label: "Upload" },
  { value: "email", label: "Email" },
  { value: "graph", label: "Graph" },
  { value: "gmail", label: "Gmail" },
  { value: "csv", label: "CSV" },
];

function displayLabel(value: string): string {
  return value
    .replaceAll("_", " ")
    .replace(/\b\w/g, (character) => character.toUpperCase());
}

function kindLabel(kind: string): string {
  return (
    KINDS.find((entry) => entry.value === kind)?.label ?? displayLabel(kind)
  );
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasInjectionSignals(meta: Readonly<Record<string, unknown>>): boolean {
  const signals = meta.injection_signals;
  if (Array.isArray(signals)) return signals.length > 0;
  if (typeof signals === "string") return signals.trim() !== "";
  if (isRecord(signals)) return Object.keys(signals).length > 0;
  return signals === true;
}

function documentReason(
  meta: Readonly<Record<string, unknown>>,
): string | undefined {
  for (const key of ["reason", "quarantine_reason", "status_reason", "error"]) {
    const reason = meta[key];
    if (typeof reason === "string" && reason.trim() !== "") return reason;
  }
  return undefined;
}

function isTabularDocument(document: Document): boolean {
  const filename = document.filename?.toLowerCase() ?? "";
  return (
    document.mime === "text/csv" ||
    document.mime === "application/csv" ||
    document.mime === "application/vnd.ms-excel" ||
    document.mime ===
      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" ||
    filename.endsWith(".csv") ||
    filename.endsWith(".xls") ||
    filename.endsWith(".xlsx")
  );
}

function sourceLabel(source: DocumentSource): string {
  return source === "csv" ? "CSV" : displayLabel(source);
}

export function DocumentsTable({
  search,
  onSearchChange,
  onDocumentCreated,
  highlight,
}: DocumentsTableProps): ReactElement {
  const [uploadOpen, setUploadOpen] = useState(false);
  const timezone = useTenantTimezone();
  const queryClient = useQueryClient();
  const documentQuery = useInfiniteQuery({
    queryKey: [
      "documents",
      search.kind ?? "all",
      search.status ?? "all",
      search.source ?? "all",
      search.supplier_id ?? "all",
    ],
    initialPageParam: 0,
    queryFn: async ({ pageParam }): Promise<DocumentPage> => {
      const query: {
        limit: number;
        offset: number;
        kind?: DocumentKind;
        status?: DocumentStatus;
        source?: DocumentSource;
        supplier_id?: string;
      } = { limit: PAGE_SIZE, offset: pageParam };
      if (search.kind !== undefined) query.kind = search.kind;
      if (search.status !== undefined) query.status = search.status;
      if (search.source !== undefined) query.source = search.source;
      if (search.supplier_id !== undefined)
        query.supplier_id = search.supplier_id;

      const response = await apiClient.GET("/documents", { params: { query } });
      if (response.data === undefined) throw new Error("No documents returned");
      return response.data;
    },
    getNextPageParam: (lastPage) => {
      const nextOffset = lastPage.offset + lastPage.items.length;
      return nextOffset < lastPage.total ? nextOffset : undefined;
    },
    refetchInterval: (query) =>
      documentsRefetchInterval(
        query.state.data?.pages.flatMap((page) => page.items) ?? [],
      ),
    refetchOnWindowFocus: true,
  });

  const importsQuery = useQuery({
    queryKey: ["imports"],
    queryFn: async (): Promise<ImportRun[]> => {
      const response = await apiClient.GET("/imports", {});
      if (response.data === undefined) throw new Error("No imports returned");
      return response.data;
    },
  });

  const suppliersQuery = useQuery({
    queryKey: ["suppliers", "documents"],
    queryFn: async (): Promise<Supplier[]> => {
      const response = await apiClient.GET("/suppliers", {
        params: { query: { limit: 200 } },
      });
      return response.data?.items ?? [];
    },
  });

  const documents = useMemo(
    () => documentQuery.data?.pages.flatMap((page) => page.items) ?? [],
    [documentQuery.data?.pages],
  );
  const importsByDocument = useMemo(() => {
    const latest = new Map<string, ImportRun>();
    for (const run of importsQuery.data ?? []) {
      if (!latest.has(run.document_id)) latest.set(run.document_id, run);
    }
    return latest;
  }, [importsQuery.data]);
  const supplierNames = useMemo(
    () =>
      new Map(
        (suppliersQuery.data ?? []).map((supplier) => [
          supplier.id,
          supplier.name,
        ]),
      ),
    [suppliersQuery.data],
  );

  function handleDocumentCreated(document: Document, message?: string): void {
    // A duplicate keeps the panel open so its "Already uploaded as" message stays readable.
    if (message === undefined) setUploadOpen(false);
    if (onDocumentCreated !== undefined) {
      onDocumentCreated(document);
    } else {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    }
  }

  return (
    <section aria-labelledby="documents-heading" className="max-w-7xl">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 id="documents-heading" className="text-lg font-semibold">
            Documents
          </h1>
          <p className="mt-1 text-xs text-mut">
            Files received by the tenant, with processing state and import
            outcomes.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <Link className="underline" to="/setup/email">
            Email ingestion setup
          </Link>
          <button
            type="button"
            className="border border-fg px-3 py-1.5 font-semibold hover:bg-fg hover:text-bg"
            onClick={() => {
              setUploadOpen((open) => !open);
            }}
          >
            {uploadOpen ? "Close upload" : "Upload document"}
          </button>
        </div>
      </div>

      {uploadOpen ? (
        <div className="mt-5 max-w-xl">
          <UploadFile onCreated={handleDocumentCreated} />
        </div>
      ) : null}

      <div className="mt-6 flex flex-wrap items-end gap-3 text-xs">
        <label className="grid gap-1 text-[11px] text-mut">
          Kind
          <select
            aria-label="Kind filter"
            className="border border-line bg-bg px-2 py-1 text-xs text-fg"
            value={search.kind ?? ""}
            onChange={(event) =>
              onSearchChange?.("kind", event.currentTarget.value)
            }
          >
            <option value="">All kinds</option>
            {KINDS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-[11px] text-mut">
          Status
          <select
            aria-label="Status filter"
            className="border border-line bg-bg px-2 py-1 text-xs text-fg"
            value={search.status ?? ""}
            onChange={(event) =>
              onSearchChange?.("status", event.currentTarget.value)
            }
          >
            <option value="">All statuses</option>
            {STATUSES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-[11px] text-mut">
          Source
          <select
            aria-label="Source filter"
            className="border border-line bg-bg px-2 py-1 text-xs text-fg"
            value={search.source ?? ""}
            onChange={(event) =>
              onSearchChange?.("source", event.currentTarget.value)
            }
          >
            <option value="">All sources</option>
            {SOURCES.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label className="grid gap-1 text-[11px] text-mut">
          Supplier
          <select
            aria-label="Supplier filter"
            className="min-w-48 border border-line bg-bg px-2 py-1 text-xs text-fg"
            value={search.supplier_id ?? ""}
            onChange={(event) =>
              onSearchChange?.("supplier_id", event.currentTarget.value)
            }
          >
            <option value="">All suppliers</option>
            {(suppliersQuery.data ?? []).map((supplier) => (
              <option key={supplier.id} value={supplier.id}>
                {supplier.name}
              </option>
            ))}
          </select>
        </label>
      </div>

      {documentQuery.isPending ? (
        <p className="mt-6 text-xs text-mut" role="status">
          Loading documents
        </p>
      ) : null}
      {documentQuery.isError ? (
        <p className="mt-6 text-xs text-bad" role="alert">
          Unable to load documents
        </p>
      ) : null}
      {!documentQuery.isPending &&
      !documentQuery.isError &&
      documents.length === 0 ? (
        <p className="mt-6 text-xs text-mut">
          No documents match these filters.
        </p>
      ) : null}

      {documents.length > 0 ? (
        <div
          className="mt-6 overflow-x-auto"
          tabIndex={0}
          aria-label="Documents"
        >
          {/* Focusable so a keyboard can scroll the table sideways (axe scrollable-region-focusable). */}
          <table
            data-testid="documents-table"
            className="w-full min-w-[72rem] border-collapse text-xs"
          >
            <thead>
              <tr className="border-b border-line text-left text-mut">
                <th className="py-2 pr-4 font-normal">ID</th>
                <th className="py-2 pr-4 font-normal">Document</th>
                <th className="py-2 pr-4 font-normal">Source</th>
                <th className="py-2 pr-4 font-normal">Supplier</th>
                <th className="py-2 pr-4 font-normal">Type</th>
                <th className="py-2 pr-4 font-normal">Status</th>
                <th className="py-2 pr-4 font-normal">Pipeline</th>
                <th className="py-2 pr-4 font-normal">Import</th>
                <th className="py-2 font-normal">At</th>
              </tr>
            </thead>
            <tbody>
              {documents.map((document) => {
                const run = importsByDocument.get(document.id);
                const reason = documentReason(document.meta);
                const flagged = hasInjectionSignals(document.meta);
                const needsReview =
                  document.status === "quarantined" ||
                  document.status === "review";
                return (
                  <tr
                    key={document.id}
                    data-testid="document-row"
                    aria-current={
                      document.id === highlight ? "true" : undefined
                    }
                    className={`border-b border-line/60 align-top ${document.id === highlight ? "bg-sur" : ""}`}
                  >
                    <td className="whitespace-nowrap py-3 pr-4 font-mono text-[11px] text-mut">
                      {document.id.slice(0, 8)}
                    </td>
                    <td className="max-w-xs py-3 pr-4">
                      <p
                        className="truncate"
                        title={document.filename ?? undefined}
                      >
                        {document.display_name ?? "Unnamed document"}
                      </p>
                      {/* An email reads as its subject (#605); its file name stays visible. */}
                      {document.filename !== null &&
                      document.display_name !== document.filename ? (
                        <p className="truncate font-mono text-[10px] text-mut">
                          {document.filename}
                        </p>
                      ) : null}
                      {flagged ? (
                        <span className="mt-1 inline-block border border-warn px-1 py-0.5 text-[10px] text-warn">
                          Instruction-like content
                        </span>
                      ) : null}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-mut">
                      {sourceLabel(document.source)}
                    </td>
                    <td className="max-w-xs truncate py-3 pr-4">
                      {document.supplier_id === null
                        ? "Unassigned"
                        : (supplierNames.get(document.supplier_id) ??
                          document.supplier_id.slice(0, 8))}
                    </td>
                    <td className="whitespace-nowrap py-3 pr-4 text-mut">
                      {kindLabel(document.kind)}
                    </td>
                    <td className="py-3 pr-4">
                      <StatusBadge status={document.status} />
                      {needsReview ? (
                        <div>
                          {reason ? (
                            <p className="mt-1 max-w-xs text-[11px] text-bad">
                              {reason}
                            </p>
                          ) : null}
                          <a
                            className="mt-1 inline-block underline"
                            href="/review?subject_type=document"
                          >
                            Review queue
                          </a>
                        </div>
                      ) : null}
                    </td>
                    <td className="py-3 pr-4">
                      <PipelineStages meta={document.meta} />
                    </td>
                    <td className="py-3 pr-4">
                      {run ? (
                        <ImportProgress run={run} />
                      ) : (
                        <span className="text-mut">No import</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap py-3 text-mut">
                      {formatTenantDate(document.created_at, timezone)}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : null}

      {documentQuery.hasNextPage ? (
        <button
          type="button"
          className="mt-5 border border-line px-3 py-1.5 text-xs hover:border-fg"
          disabled={documentQuery.isFetchingNextPage}
          onClick={() => void documentQuery.fetchNextPage()}
        >
          {documentQuery.isFetchingNextPage ? "Loading more" : "More documents"}
        </button>
      ) : null}
    </section>
  );
}

export { isTabularDocument };
