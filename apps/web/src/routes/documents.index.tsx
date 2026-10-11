import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import { DocumentDetail } from "@/components/documents/DocumentDetail";
import {
  DocumentsTable,
  KINDS,
  SOURCES,
  STATUSES,
  TAB_IDS,
  documentSuppliersQuery,
  ingestAddressQuery,
  pick,
  type DocumentsSearch,
} from "@/components/documents/DocumentsTable";
import { CopyField } from "@/components/email/CopyField";
import { UploadFile } from "@/components/UploadFile";
import { isSpreadsheet } from "@/lib/documentPipeline";

const text = (value: unknown): string | undefined => (typeof value === "string" && value !== "" ? value : undefined);

export const Route = createFileRoute("/documents/")({
  // Unknown values read as unset; the router drops unset keys from the URL.
  validateSearch: (search): DocumentsSearch => ({
    kind: pick(KINDS, search.kind),
    status: pick(STATUSES, search.status),
    source: pick(SOURCES, search.source),
    supplier_id: text(search.supplier_id),
    group: pick(TAB_IDS, search.group),
    selected: text(search.selected),
    highlight: text(search.highlight),
  }),
  component: DocumentsPage,
});

/** Documents: the drop box on top, then the inbox list with the selected file's live steps beside it. */
export function DocumentsPage(): ReactElement {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const search = Route.useSearch();
  const suppliers = useQuery(documentSuppliersQuery);
  const address = useQuery(ingestAddressQuery);
  const [supplierId, setSupplierId] = useState<string | null>(null);
  const selected = search.selected ?? search.highlight;

  useEffect(() => {
    document.title = "Documents · APRON";
  }, []);

  function updateSearch(patch: Partial<DocumentsSearch>): void {
    void navigate({ to: "/documents", search: (current) => ({ ...current, ...patch }) });
  }

  // One spreadsheet goes straight to mapping; one other file opens beside the list; several stay put.
  function handleCreated(
    created: components["schemas"]["DocumentRead"],
    _message: string | undefined,
    batch: number,
  ): void {
    void queryClient.invalidateQueries({ queryKey: ["documents"] });
    if (batch !== 1) return;
    if (isSpreadsheet(created)) {
      void navigate({ to: "/documents/$id/map", params: { id: created.id } });
    } else {
      updateSearch({ selected: created.id, highlight: undefined });
    }
  }

  const ingestAddress = address.data?.ingest_address ?? null;

  return (
    <section aria-labelledby="documents-heading" className="max-w-7xl">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 id="documents-heading" className="text-lg font-semibold">
            Documents
          </h1>
          <p className="mt-0.5 text-xs text-mut">Everything APRON reads, and what it found in each file.</p>
        </div>
        {ingestAddress === null ? (
          address.isPending ? null : (
            <Link className="text-xs text-mut underline underline-offset-2 hover:text-fg" to="/setup/email">
              Set up email forwarding
            </Link>
          )
        ) : (
          <CopyField label="Forward supplier mail to" value={ingestAddress} testId="documents-ingest-address" />
        )}
      </div>

      <div className="mt-4">
        <UploadFile
          onCreated={handleCreated}
          supplier={{
            suppliers: suppliers.data ?? [],
            supplierId,
            onSupplierChange: (id) => {
              setSupplierId(id === "" ? null : id);
            },
            optional: true,
          }}
        />
      </div>

      <div className="mt-4 grid overflow-hidden rounded-[10px] border border-line md:min-h-[470px] md:grid-cols-[380px_minmax(0,1fr)]">
        <div
          className={`min-w-0 border-line md:order-none md:border-r md:border-t-0 ${selected === undefined ? "" : "order-2 border-t"}`}
        >
          <DocumentsTable search={search} onSearchChange={updateSearch} />
        </div>
        <div className={`min-w-0 ${selected === undefined ? "hidden md:block" : "order-1 md:order-none"}`}>
          {selected === undefined ? (
            <p className="p-5 text-xs text-dim">Pick a document to see every step APRON took with it.</p>
          ) : (
            <DocumentDetail
              key={selected}
              documentId={selected}
              onSelect={(id) => {
                updateSearch({ selected: id });
              }}
              onClose={() => {
                updateSearch({ selected: undefined, highlight: undefined });
              }}
            />
          )}
        </div>
      </div>
    </section>
  );
}
