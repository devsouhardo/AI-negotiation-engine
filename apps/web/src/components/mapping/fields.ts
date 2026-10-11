import type { components } from "@/api/types";

type Schemas = components["schemas"];
export type Template = Schemas["Template"];
export type MappingTarget = Schemas["MappingTarget"];
type MappingValidation = Schemas["MappingValidation"];

export const TEMPLATE_LABELS: Record<Template, string> = {
  po: "Purchase order",
  invoice: "Invoice",
  item_master: "Item list",
};

const KIND_TEMPLATE: Partial<Record<Schemas["DocumentKind"], Template>> = {
  po: "po",
  invoice: "invoice",
  item_list: "item_master",
};

/** The template a person chose at upload (`meta.kind_source = "user"`); null when nobody chose one. */
export function templateFromUpload(document: {
  kind: Schemas["DocumentKind"];
  meta: Readonly<Record<string, unknown>>;
}): Template | null {
  if (document.meta.kind_source !== "user") return null;
  return KIND_TEMPLATE[document.kind] ?? null;
}

function squash(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]/gu, "");
}

function words(name: string): string {
  return ` ${name
    .toLowerCase()
    .split(/[^a-z0-9]+/u)
    .filter(Boolean)
    .join(" ")} `;
}

/** Fields whose header is the field's own name ("Order Date" for ordered_at), mapped up front. */
export function matchByName(
  columns: readonly string[],
  targets: readonly MappingTarget[],
): Record<string, string> {
  const byName = new Map(columns.map((column) => [squash(column), column]));
  return Object.fromEntries(
    targets.flatMap((target) => {
      const column =
        byName.get(squash(target.label)) ?? byName.get(squash(target.key));
      return column === undefined ? [] : [[target.key, column]];
    }),
  );
}

// Words that suggest a column holds a field. Only a hint for a person to confirm: nothing is mapped
// from these. Every field also matches its own label's words.
const HINTS: Readonly<Record<string, readonly string[]>> = {
  po_number: ["po", "purchase order", "order number", "order no"],
  invoice_number: ["invoice", "inv"],
  ordered_at: ["date", "ordered"],
  issued_at: ["date", "issued"],
  paid_at: ["paid", "payment"],
  supplier_name: ["supplier", "vendor", "seller"],
  supplier_sku: ["sku", "item", "part", "code"],
  description: ["desc", "item", "product", "name"],
  quantity: ["qty", "quantity", "units"],
  unit_price: ["price", "cost", "rate"],
  currency: ["currency", "ccy", "cur", "curr"],
  tax_included: ["tax", "vat", "gst"],
  tax_rate: ["tax", "vat", "gst"],
  site: ["site", "location", "ship to", "store", "plant", "branch"],
  pack_name: ["pack"],
  units_per_pack: ["per pack", "pack size", "pack qty"],
  base_unit: ["unit", "uom"],
};

/** Columns not used by another field whose header suggests this field, at most three. */
export function candidateColumns(
  target: MappingTarget,
  columns: readonly string[],
  columnMap: Readonly<Record<string, string>>,
): string[] {
  const used = new Set(Object.values(columnMap));
  const hints = [target.label.toLowerCase(), ...(HINTS[target.key] ?? [])];
  return columns
    .filter((column) => !used.has(column))
    .filter((column) =>
      hints.some((hint) => words(column).includes(` ${hint} `)),
    )
    .slice(0, 3);
}

export type FieldRow = MappingTarget & {
  /** missing: required and still unfilled; filled: has a column or a default; open: optional and empty. */
  state: "missing" | "filled" | "open";
};

/**
 * Field rows in screen order: required fields still unfilled first, then the other required
 * fields, then optional ones, each group in the API's order. `missingRequired` adds fields the
 * API requires only in context (currency without a default, tax_included for per-row tax).
 */
export function orderFields(
  targets: readonly MappingTarget[],
  missingRequired: readonly string[],
  filled: ReadonlySet<string>,
): FieldRow[] {
  const rank = (row: FieldRow): number =>
    row.state === "missing" ? 0 : row.required ? 1 : 2;
  return targets
    .map((target): FieldRow => {
      const required = target.required || missingRequired.includes(target.key);
      const state = filled.has(target.key)
        ? "filled"
        : required
          ? "missing"
          : "open";
      return { ...target, required, state };
    })
    .map((row, index) => ({ row, index }))
    .sort(
      (left, right) =>
        rank(left.row) - rank(right.row) || left.index - right.index,
    )
    .map(({ row }) => row);
}

/** "A", "A and B", "A, B and C". */
export function joinWords(items: readonly string[], last = "and"): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} ${last} ${items.at(-1) ?? ""}`;
}

/** The first thing standing between this mapping and an import, in words; null when nothing does. */
export function startBlocker(
  validation: MappingValidation,
  filled: ReadonlySet<string>,
  labels: Readonly<Record<string, string>>,
  taxChosen: boolean,
): string | null {
  const label = (key: string): string => labels[key] ?? key;
  const missing = validation.missing_required.filter((key) => !filled.has(key));
  if (missing.length > 0)
    return `Map ${joinWords(missing.map(label))} to start.`;
  const conflict = validation.conflicts[0];
  if (conflict !== undefined) {
    return `${conflict.column} fills both ${joinWords(conflict.targets.map(label))}; give each its own column.`;
  }
  const unknown = validation.unknown_columns[0];
  if (unknown !== undefined) return `${unknown} is not a column in this file.`;
  if (!taxChosen) return "Choose a tax convention to continue.";
  return null;
}

/** The API's mapping warnings in plain words; an unrecognised warning is shown as the API wrote it. */
export function warningText(warning: string): string {
  if (warning.startsWith("inclusive prices need tax_rate")) {
    return "Map Tax rate too: without it, prices that include tax cannot be compared.";
  }
  if (warning.startsWith("site is unmapped")) {
    return "Site is not mapped, so every row goes to your default site.";
  }
  return warning;
}

export type SampleRow = Schemas["DocumentColumnsRead"]["sample"][number];

/** A parsed cell as text: list cells (repeated headers) joined, blanks empty. */
export function cellText(value: SampleRow[string] | undefined): string {
  if (value === null || value === undefined) return "";
  return Array.isArray(value) ? value.join(", ") : value;
}

/** The first non-blank value of a column in the sample rows. */
export function firstSample(
  sample: readonly SampleRow[],
  column: string,
): string {
  return (
    sample.map((row) => cellText(row[column])).find((text) => text !== "") ?? ""
  );
}
