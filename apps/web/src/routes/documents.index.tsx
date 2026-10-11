import { createFileRoute, useNavigate } from "@tanstack/react-router";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { ReactElement } from "react";

import type { components } from "@/api/types";
import {
  DocumentsTable,
  type DocumentsSearch,
  type DocumentsSearchKey,
  isTabularDocument,
} from "@/components/documents/DocumentsTable";

type DocumentKind = components["schemas"]["DocumentKind"];
type DocumentSource = components["schemas"]["DocumentSource"];
type DocumentStatus = components["schemas"]["DocumentStatus"];

const KINDS: ReadonlyArray<DocumentKind> = [
  "quote",
  "invoice",
  "contract",
  "po",
  "item_list",
  "email",
  "other",
  "unknown",
];
const STATUSES: ReadonlyArray<DocumentStatus> = [
  "received",
  "parsed",
  "classified",
  "extracted",
  "review",
  "quarantined",
  "failed",
];
const SOURCES: ReadonlyArray<DocumentSource> = [
  "upload",
  "email",
  "graph",
  "gmail",
  "csv",
];

function enumValue<T extends string>(
  value: unknown,
  allowed: ReadonlyArray<T>,
): T | undefined {
  return typeof value === "string" && allowed.includes(value as T)
    ? (value as T)
    : undefined;
}

type DocumentsRouteSearch = DocumentsSearch & { highlight?: string };

export const Route = createFileRoute("/documents/")({
  validateSearch: (search): DocumentsRouteSearch => {
    const next: DocumentsRouteSearch = {};
    if (typeof search.highlight === "string" && search.highlight !== "")
      next.highlight = search.highlight;
    const kind = enumValue(search.kind, KINDS);
    const status = enumValue(search.status, STATUSES);
    const source = enumValue(search.source, SOURCES);
    if (kind !== undefined) next.kind = kind;
    if (status !== undefined) next.status = status;
    if (source !== undefined) next.source = source;
    if (typeof search.supplier_id === "string")
      next.supplier_id = search.supplier_id;
    return next;
  },
  component: DocumentsPage,
});

export function DocumentsPage(): ReactElement {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const search = Route.useSearch();

  useEffect(() => {
    document.title = "Documents · APRON";
  }, []);

  function updateSearch(key: DocumentsSearchKey, value: string): void {
    void navigate({
      to: "/documents",
      search: (current) => {
        const next = { ...current };
        if (value === "") {
          if (key === "kind") delete next.kind;
          if (key === "status") delete next.status;
          if (key === "source") delete next.source;
          if (key === "supplier_id") delete next.supplier_id;
        } else if (key === "kind") {
          next.kind = value as DocumentKind;
        } else if (key === "status") {
          next.status = value as DocumentStatus;
        } else if (key === "source") {
          next.source = value as DocumentSource;
        } else {
          next.supplier_id = value;
        }
        return next;
      },
    });
  }

  function handleDocumentCreated(
    document: components["schemas"]["DocumentRead"],
  ): void {
    if (isTabularDocument(document)) {
      void navigate({ to: "/documents/$id/map", params: { id: document.id } });
    } else {
      void queryClient.invalidateQueries({ queryKey: ["documents"] });
    }
  }

  return (
    <DocumentsTable
      search={search}
      highlight={search.highlight}
      onSearchChange={updateSearch}
      onDocumentCreated={handleDocumentCreated}
    />
  );
}
