import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactElement } from "react";

import { importsQuery, latestRuns } from "@/components/documents/DocumentsTable";
import { buttonClass } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status";
import { useNow } from "@/components/ui/StepTimeline";
import { ErrorState, Skeleton } from "@/components/ui/states";
import { documentGroup, rowStatus } from "@/lib/documentPipeline";
import { openReviewQuery } from "@/lib/journeyQueries";
import { failureReason } from "@/lib/staleNote";
import { formatTenantDay, useTenantTimezone } from "@/lib/tenantTime";

import { supplierDocumentsQuery } from "./queries";
import { Section } from "./Section";

/** "Documents": the newest files from this supplier with where each stands, and a way to all of them. */
export function SupplierDocuments({
  supplierId,
  supplierName,
}: {
  supplierId: string;
  supplierName: string;
}): ReactElement {
  const timezone = useTenantTimezone();
  const query = useQuery(supplierDocumentsQuery(supplierId));
  const imports = useQuery(importsQuery);
  const openReview = useQuery(openReviewQuery);
  const runs = latestRuns(imports.data);
  const documents = query.data?.items ?? [];
  const now = useNow(documents.some((document) => documentGroup(document, runs.get(document.id)?.status) === "working"));

  return (
    <Section title="Documents" note={query.data?.total}>
      {query.isError ? (
        <ErrorState
          message={`Couldn't load documents: ${failureReason(query.error)}.`}
          stale={query.data !== undefined}
          onRetry={() => void query.refetch()}
        />
      ) : null}
      {query.isPending ? (
        <div role="status" aria-label="Loading documents" className="grid gap-2 py-2.5">
          <Skeleton className="h-2.5 w-4/5" />
          <Skeleton className="h-2.5 w-2/3" />
        </div>
      ) : null}
      {query.data !== undefined && documents.length === 0 ? (
        <p className="py-2 text-mut">No documents from this supplier yet.</p>
      ) : null}
      {documents.length > 0 ? (
        <ul>
          {documents.map((document) => {
            const status = rowStatus({ document, run: runs.get(document.id), supplierName, now });
            const review = (openReview.data ?? []).find(
              (item) =>
                item.subject_type === "document" &&
                (item.subject_id === document.id || item.subject_id === document.parent_document_id),
            );
            // Two rows on a phone (name and day, then state and button), one line from sm up.
            return (
              <li
                key={document.id}
                className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-b border-[#191919] py-2 sm:grid-cols-[minmax(0,1fr)_92px_160px_112px]"
              >
                <Link to="/documents" search={{ selected: document.id }} className="min-w-0 truncate hover:underline">
                  {document.display_name ?? document.filename ?? "Unnamed document"}
                </Link>
                <span className="whitespace-nowrap text-right text-dim sm:text-left">
                  {formatTenantDay(document.created_at, timezone)}
                </span>
                <StatusDot tone={status.tone} className="min-w-0">
                  {status.text}
                </StatusDot>
                <span className="text-right">
                  {status.action === "review" ? (
                    <Link
                      to="/review"
                      search={review === undefined ? {} : { id: review.id }}
                      className={buttonClass(status.tone === "need" ? "need" : "secondary", "sm")}
                    >
                      {document.status === "quarantined" ? "Review sender" : "Review"}
                    </Link>
                  ) : status.action === "map" ? (
                    <Link to="/documents/$id/map" params={{ id: document.id }} className={buttonClass("need", "sm")}>
                      Map columns
                    </Link>
                  ) : null}
                </span>
              </li>
            );
          })}
        </ul>
      ) : null}
      {query.data !== undefined && query.data.total > 0 ? (
        <p className="mt-1.5 text-[11.5px]">
          <Link
            to="/documents"
            search={{ supplier_id: supplierId }}
            className="underline decoration-[#555] underline-offset-2"
          >
            All {query.data.total} in Documents
          </Link>
        </p>
      ) : null}
    </Section>
  );
}
