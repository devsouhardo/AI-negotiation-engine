import type { components } from "@/api/types";
import type { TaxConvention } from "@/components/mapping/TaxConventionChoice";

type Template = components["schemas"]["Template"];

export type MappingDraft = {
  template: Template;
  /** null until the person changes a column: the screen shows its name matches instead. */
  columnMap: Record<string, string> | null;
  /** The currency to use when the file has no currency column, e.g. "USD". */
  currencyDefault: string | null;
  taxConvention: TaxConvention | null;
  mappingName: string;
};

function draftKey(documentId: string): string {
  return `mapping.draft.${documentId}`;
}

function isMappingDraft(value: unknown): value is MappingDraft {
  if (typeof value !== "object" || value === null) return false;
  const draft = value as Record<string, unknown>;
  return (
    typeof draft.template === "string" &&
    typeof draft.mappingName === "string" &&
    typeof draft.columnMap === "object" &&
    (draft.currencyDefault === null ||
      typeof draft.currencyDefault === "string") &&
    (draft.taxConvention === null || typeof draft.taxConvention === "string")
  );
}

export function readMappingDraft(documentId: string): MappingDraft | null {
  if (typeof globalThis.localStorage === "undefined") return null;
  const raw = globalThis.localStorage.getItem(draftKey(documentId));
  if (raw === null) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    return isMappingDraft(parsed) ? parsed : null;
  } catch {
    return null;
  }
}

export function writeMappingDraft(
  documentId: string,
  draft: MappingDraft,
): void {
  if (typeof globalThis.localStorage === "undefined") return;
  globalThis.localStorage.setItem(draftKey(documentId), JSON.stringify(draft));
}

export function clearMappingDraft(documentId: string): void {
  if (typeof globalThis.localStorage === "undefined") return;
  globalThis.localStorage.removeItem(draftKey(documentId));
}
