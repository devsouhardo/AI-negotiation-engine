import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";
import type { ReactElement } from "react";

import { isApiError, isNotFoundError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { StepTimeline, formatDuration, useNow } from "@/components/ui/StepTimeline";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/states";
import { apiClient } from "@/lib/apiClient";
import { isAdmin, useRole } from "@/lib/auth";
import {
  KIND_LABEL,
  LONG_RUNNING_MS,
  arrival,
  documentGroup,
  isRetryable,
  documentReason,
  documentSteps,
  formatBytes,
  isInFlight,
  isSpreadsheet,
  kindsForMime,
  mapLabel,
  reviewSearch,
  rowStatus,
  runningStep,
  senderAddress,
  supplierSource,
  typeSource,
  type Document,
  type UploadKind,
} from "@/lib/documentPipeline";
import { openOriginal, originalFailure } from "@/lib/documentOriginal";
import { openReviewQuery } from "@/lib/journeyQueries";
import { formatTenantDateTime, useTenantTimezone } from "@/lib/tenantTime";

import {
  DOCUMENTS_POLL_MS,
  documentSuppliersQuery,
  importsQuery,
  ingestAddressQuery,
  latestRuns,
} from "./DocumentsTable";
import { ImportProgress } from "./ImportProgress";

function hasInjectionSignals(meta: Document["meta"]): boolean {
  const signals = meta.injection_signals;
  return Array.isArray(signals) && signals.length > 0;
}

function plural(count: number, one: string): string {
  return `${count.toString()} ${one}${count === 1 ? "" : "s"}`;
}

function kindChangeFailure(error: unknown): string {
  if (isApiError(error) && error.type === "document_busy")
    return "A step is running on this file. Change its type once it finishes.";
  if (isApiError(error) && error.type === "document_kind_locked")
    return "This file keeps its type: it was already read, imported or held.";
  return "The type did not change. Try again.";
}

/** "2 required fields have no column yet", from the API's count (#784). */
function mapSentence(left: number | null): string {
  if (left === null) return "Match its columns to APRON's fields and the import starts.";
  if (left === 0) return "Every required field matched a column by name. Check them and the import starts.";
  return `${left === 1 ? "1 required field has" : `${left.toString()} required fields have`} no column yet. Map ${left === 1 ? "it" : "them"} and the import starts.`;
}

/**
 * The selected document, live: how its type and supplier were decided, when it arrived,
 * every pipeline step with clock time and duration, and the way out when it stopped.
 */
export function DocumentDetail({
  documentId,
  onSelect,
  onClose,
}: {
  documentId: string;
  onSelect: (documentId: string) => void;
  onClose: () => void;
}): ReactElement {
  const timezone = useTenantTimezone();
  const admin = isAdmin(useRole());
  const queryClient = useQueryClient();
  const [confirming, setConfirming] = useState(false);
  // The type picked in Change type; undefined while the picker is closed.
  const [nextKind, setNextKind] = useState<UploadKind | undefined>(undefined);
  const detail = useQuery({
    queryKey: ["documents", "detail", documentId],
    queryFn: async () => {
      const { data } = await apiClient.GET("/documents/{document_id}", {
        params: { path: { document_id: documentId } },
      });
      if (data === undefined) throw new Error("No document returned");
      return data;
    },
    refetchInterval: (query) =>
      query.state.data !== undefined && isInFlight(query.state.data) ? DOCUMENTS_POLL_MS : false,
  });
  const imports = useQuery(importsQuery);
  const suppliers = useQuery(documentSuppliersQuery);
  const openReview = useQuery(openReviewQuery);
  const address = useQuery(ingestAddressQuery);
  const remove = useMutation({
    mutationFn: async () => {
      await apiClient.DELETE("/documents/{document_id}", { params: { path: { document_id: documentId } } });
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["documents"] });
      onClose();
    },
  });
  const retry = useMutation({
    mutationFn: async () => {
      await apiClient.POST("/documents/{document_id}/retry", { params: { path: { document_id: documentId } } });
    },
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["documents"] }),
        queryClient.invalidateQueries({ queryKey: ["review"] }),
      ]);
    },
  });
  const changeKind = useMutation({
    mutationFn: async (kind: UploadKind) => {
      await apiClient.PATCH("/documents/{document_id}", {
        params: { path: { document_id: documentId } },
        body: { kind },
      });
    },
    onSuccess: async () => {
      setNextKind(undefined);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["documents"] }),
        queryClient.invalidateQueries({ queryKey: ["review"] }),
      ]);
    },
  });
  const original = useMutation({ mutationFn: () => openOriginal(documentId) });
  const now = useNow(detail.data !== undefined && isInFlight(detail.data));

  const back = (
    <button type="button" className={`md:hidden ${buttonClass("ghost", "sm")}`} onClick={onClose}>
      Back to list
    </button>
  );

  const document = detail.data;
  if (document === undefined) {
    if (detail.isError) {
      return (
        <div className="p-5">
          {back}
          {isNotFoundError(detail.error) ? (
            <EmptyState title="This document is gone." reason="It was removed. Pick another from the list." />
          ) : (
            <ErrorState
              message="This document did not load."
              onRetry={() => {
                void detail.refetch();
              }}
            />
          )}
        </div>
      );
    }
    return (
      <div role="status" aria-label="Loading document" className="grid gap-3 p-5">
        <Skeleton className="h-4 w-2/3" />
        <Skeleton className="h-2.5 w-1/3" />
        <Skeleton className="mt-3 h-2.5 w-1/2" />
        <Skeleton className="h-2.5 w-2/5" />
        <Skeleton className="mt-3 h-24 w-full" />
      </div>
    );
  }

  const run = latestRuns(imports.data).get(document.id);
  const names = new Map((suppliers.data ?? []).map((supplier) => [supplier.id, supplier.name]));
  const supplierName = document.supplier_id === null ? undefined : names.get(document.supplier_id);
  const steps = documentSteps({ document, run, supplierName });
  const running = runningStep(steps, now);
  const reason = documentReason(document);
  const group = documentGroup(document, run?.status);
  const type = typeSource(document);
  const matched = supplierSource(document);
  const sender = document.kind === "email" ? senderAddress(document) : null;
  const name = document.display_name ?? document.filename ?? "Unnamed document";
  const files = document.children.length;
  const subline =
    sender !== null
      ? [`Email from ${sender}`, files > 0 ? `${plural(files, "file")} attached` : null]
      : [
          document.filename !== name ? document.filename : null,
          document.size === null ? null : formatBytes(document.size),
        ];
  const created = Date.parse(document.created_at);
  const finished = Math.max(...steps.map((step) => (step.finishedAt ? Date.parse(step.finishedAt) : 0)));
  const live = isInFlight(document);
  const removable = document.status === "quarantined" || document.status === "failed";
  // The API refuses a held, read or imported file, and a type its file format cannot be.
  const kinds = kindsForMime(document.mime);
  const retypable =
    kinds.length > 0 && run === undefined && document.status !== "quarantined" && document.status !== "extracted";

  return (
    <div key={documentId} data-testid="document-detail" className="animate-fade p-5 text-xs">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 className="truncate text-base font-semibold">{name}</h2>
          <p className="mt-0.5 truncate text-[11.5px] text-dim">
            {subline.filter((part) => part !== null).join(" · ")}
          </p>
        </div>
        <div className="flex shrink-0 flex-wrap justify-end gap-2">
          {retypable && nextKind === undefined ? (
            <button
              type="button"
              className={buttonClass("secondary", "sm")}
              onClick={() => {
                changeKind.reset();
                setNextKind(kinds.find((kind) => kind === document.kind) ?? kinds[0]);
              }}
            >
              Change type
            </button>
          ) : null}
          {document.raw_deleted_at === null ? (
            <button
              type="button"
              className={buttonClass("secondary", "sm")}
              disabled={original.isPending}
              onClick={() => {
                original.mutate();
              }}
            >
              Open original
            </button>
          ) : null}
          {back}
        </div>
      </div>
      {original.isError ? (
        <p role="alert" className="mt-2 text-bad">
          {originalFailure(original.error)}
        </p>
      ) : null}

      {nextKind === undefined ? null : (
        <form
          aria-label="Change type"
          className="mt-3 border-l-2 border-line bg-sur px-3 py-2"
          onSubmit={(event) => {
            event.preventDefault();
            changeKind.mutate(nextKind);
          }}
        >
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Type"
              className="rounded-md border border-line bg-bg px-2 py-1 text-fg"
              value={nextKind}
              onChange={(event) => {
                setNextKind(kinds.find((kind) => kind === event.target.value));
              }}
            >
              {kinds.map((kind) => (
                <option key={kind} value={kind}>
                  {KIND_LABEL[kind]}
                </option>
              ))}
            </select>
            <button
              type="submit"
              className={buttonClass("primary", "sm")}
              disabled={changeKind.isPending || nextKind === document.kind}
            >
              Change
            </button>
            <button
              type="button"
              className={buttonClass("ghost", "sm")}
              onClick={() => {
                setNextKind(undefined);
              }}
            >
              Cancel
            </button>
          </div>
          <p className="mt-1.5 text-mut">APRON reads the file again as this type, and your choice stands over its own.</p>
          {changeKind.isError ? (
            <p role="alert" className="mt-1.5 text-bad">
              {kindChangeFailure(changeKind.error)}
            </p>
          ) : null}
        </form>
      )}

      <dl className="mt-3.5 grid grid-cols-[88px_minmax(0,1fr)] gap-x-3 gap-y-1.5">
        <dt className="text-dim">Type</dt>
        <dd>
          {KIND_LABEL[document.kind]}
          {type.how === null ? null : <span className="text-dim"> · {type.how}</span>}
          {type.note === null ? null : <p className="text-mut">{type.note}</p>}
        </dd>
        <dt className="text-dim">Supplier</dt>
        <dd>
          {supplierName ?? (document.supplier_id === null ? "Not matched yet" : "Matched supplier")}
          {matched === null ? null : <span className="text-dim"> · {matched}</span>}
        </dd>
        <dt className="text-dim">Arrived</dt>
        <dd>
          {formatTenantDateTime(document.created_at, timezone)}{" "}
          <span className="text-dim">· {arrival(document, address.data?.ingest_address ?? null)}</span>
        </dd>
      </dl>

      {reason === null ? null : (
        <div
          className={`mt-4 border-l-2 px-3 py-2 ${group === "needs_you" ? "border-need bg-[#0e0b03]" : "border-bad bg-[#0e0606]"}`}
        >
          <p>{reason.text}</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {group === "failed" ? null : (
              <Link
                to="/review"
                search={reviewSearch(document, openReview.data ?? [])}
                className={buttonClass(group === "needs_you" ? "need" : "secondary", "sm")}
              >
                {document.status === "quarantined" ? "Review sender" : "Review in Check"}
              </Link>
            )}
            {isRetryable(document) ? (
              <button
                type="button"
                className={buttonClass("secondary", "sm")}
                disabled={retry.isPending}
                onClick={() => {
                  retry.mutate();
                }}
              >
                {retry.isPending ? "Retrying" : "Retry"}
              </button>
            ) : null}
            {removable && admin && !confirming ? (
              <button
                type="button"
                className={buttonClass("ghost", "sm")}
                onClick={() => {
                  setConfirming(true);
                }}
              >
                Remove
              </button>
            ) : null}
            {removable && !admin ? <span className="text-dim">An admin can remove it.</span> : null}
          </div>
          {confirming ? (
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <span>Remove this file for good? It cannot be restored.</span>
              <button
                type="button"
                className={buttonClass("danger", "sm")}
                disabled={remove.isPending}
                onClick={() => {
                  remove.mutate();
                }}
              >
                Remove for good
              </button>
              <button
                type="button"
                className={buttonClass("ghost", "sm")}
                onClick={() => {
                  setConfirming(false);
                }}
              >
                Keep
              </button>
            </div>
          ) : null}
          {retry.isError ? (
            <p role="alert" className="mt-2 text-bad">
              The retry did not start. Try again.
            </p>
          ) : null}
          {remove.isError ? (
            <p role="alert" className="mt-2 text-bad">
              The file was not removed. Try again.
            </p>
          ) : null}
        </div>
      )}

      {isSpreadsheet(document) && run === undefined && document.status === "classified" ? (
        <div className="mt-4 border-l-2 border-need bg-[#0e0b03] px-3 py-2">
          <p>{mapSentence(document.columns_to_map)}</p>
          <Link to="/documents/$id/map" params={{ id: document.id }} className={`mt-2 ${buttonClass("need", "sm")}`}>
            {mapLabel(document)}
          </Link>
        </div>
      ) : null}
      {run === undefined ? null : (
        <div className="mt-4">
          <ImportProgress run={run} />
        </div>
      )}

      <div className="mt-4 border-t border-line pt-2.5">
        <StepTimeline steps={steps} timezone={timezone} label="Steps" />
      </div>

      {running !== null && running.elapsed > LONG_RUNNING_MS ? (
        <p className="mt-2 border-l-2 border-line bg-sur px-3 py-2 text-mut">
          Still running, longer than usual. Nothing is lost if you leave.
        </p>
      ) : null}
      {hasInjectionSignals(document.meta) ? (
        <p className="mt-2 border-l-2 border-line bg-sur px-3 py-2 text-mut">
          Instruction-like content: parts of this file read like orders to an AI. APRON reads them as data and never
          follows them.
        </p>
      ) : null}

      {files > 0 ? (
        <div className="mt-4 border-t border-line pt-2.5">
          <p className="text-[10px] uppercase tracking-[0.09em] text-dim">Attached files</p>
          <ul className="mt-1">
            {document.children.map((child) => {
              const status = rowStatus({ document: child, run: undefined, supplierName: undefined, now });
              return (
                <li key={child.id}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-3 py-1.5 text-left hover:text-mut"
                    onClick={() => {
                      onSelect(child.id);
                    }}
                  >
                    <span className="truncate">{child.display_name ?? child.filename ?? "Unnamed file"}</span>
                    <StatusDot tone={status.tone} className="shrink-0 text-[11px]">
                      {status.text}
                    </StatusDot>
                  </button>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      <div className="mt-4 flex flex-wrap justify-between gap-2 border-t border-line pt-2.5 text-[11px] text-dim">
        {live ? (
          <>
            <span>
              {formatDuration(now - created)} so far · checked every {formatDuration(DOCUMENTS_POLL_MS)}
            </span>
            <span>Leave any time; this keeps running.</span>
          </>
        ) : finished > created ? (
          <span>Took {formatDuration(finished - created)}</span>
        ) : null}
      </div>
    </div>
  );
}
