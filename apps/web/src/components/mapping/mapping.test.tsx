import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ColumnMapper, USE_DEFAULT } from "./ColumnMapper";
import {
  candidateColumns,
  matchByName,
  orderFields,
  startBlocker,
  templateFromUpload,
  type MappingTarget,
} from "./fields";
import { SamplePreview } from "./SamplePreview";
import { TaxConventionChoice } from "./TaxConventionChoice";

const PO_TARGETS: MappingTarget[] = [
  { key: "description", label: "Description", required: true },
  { key: "ordered_at", label: "Order date", required: true },
  { key: "po_number", label: "PO number", required: true },
  { key: "quantity", label: "Quantity", required: true },
  { key: "supplier_name", label: "Supplier name", required: true },
  { key: "unit_price", label: "Unit price", required: true },
  { key: "currency", label: "Currency", required: false },
  { key: "supplier_sku", label: "Supplier SKU", required: false },
];
const LABELS = Object.fromEntries(
  PO_TARGETS.map((target) => [target.key, target.label]),
);
const COLUMNS = [
  "PO Number",
  "Order Date",
  "Vendor",
  "Qty Ordered",
  "Qty Received",
  "Unit Cost",
];

function target(key: string): MappingTarget {
  const found = PO_TARGETS.find((candidate) => candidate.key === key);
  if (found === undefined) throw new Error(`no target ${key}`);
  return found;
}

describe("template preselection", () => {
  it("takes the template from the kind a person chose at upload", () => {
    const user = { kind_source: "user" };
    expect(templateFromUpload({ kind: "po", meta: user })).toBe("po");
    expect(templateFromUpload({ kind: "invoice", meta: user })).toBe("invoice");
    expect(templateFromUpload({ kind: "item_list", meta: user })).toBe(
      "item_master",
    );
  });

  it("leaves the picker when nobody chose a kind or the kind has no template", () => {
    expect(templateFromUpload({ kind: "po", meta: {} })).toBeNull();
    expect(
      templateFromUpload({ kind: "quote", meta: { kind_source: "user" } }),
    ).toBeNull();
  });
});

describe("column matching", () => {
  it("maps a column whose header is the field's own name, and nothing else", () => {
    expect(matchByName(COLUMNS, PO_TARGETS)).toEqual({
      po_number: "PO Number",
      ordered_at: "Order Date",
    });
  });

  it("names likely columns for an unmatched field, skipping columns already used", () => {
    expect(candidateColumns(target("quantity"), COLUMNS, {})).toEqual([
      "Qty Ordered",
      "Qty Received",
    ]);
    expect(
      candidateColumns(target("quantity"), COLUMNS, {
        supplier_sku: "Qty Received",
      }),
    ).toEqual(["Qty Ordered"]);
    expect(candidateColumns(target("unit_price"), COLUMNS, {})).toEqual([
      "Unit Cost",
    ]);
  });
});

describe("field order", () => {
  it("puts unmatched required fields first, then matched required, then optional", () => {
    const filled = new Set([
      "po_number",
      "ordered_at",
      "supplier_name",
      "description",
    ]);
    const rows = orderFields(
      PO_TARGETS,
      ["quantity", "unit_price", "currency"],
      filled,
    );
    expect(rows.map((row) => [row.key, row.state])).toEqual([
      ["quantity", "missing"],
      ["unit_price", "missing"],
      // The API requires currency here (no default chosen), so it is unmatched and required.
      ["currency", "missing"],
      ["description", "filled"],
      ["ordered_at", "filled"],
      ["po_number", "filled"],
      ["supplier_name", "filled"],
      ["supplier_sku", "open"],
    ]);
  });
});

describe("start blocker", () => {
  const validation = {
    ok: false,
    missing_required: ["quantity", "unit_price"],
    unknown_columns: [],
    conflicts: [],
    warnings: [],
    targets: PO_TARGETS,
  };

  it("names the fields still to map, then the tax convention", () => {
    expect(startBlocker(validation, new Set(), LABELS, false)).toBe(
      "Map Quantity and Unit price to start.",
    );
    const mapped = { ...validation, ok: true, missing_required: [] };
    expect(startBlocker(mapped, new Set(), LABELS, false)).toBe(
      "Choose a tax convention to continue.",
    );
    expect(startBlocker(mapped, new Set(), LABELS, true)).toBeNull();
  });

  it("explains one column feeding two value fields", () => {
    const shared = {
      ...validation,
      missing_required: [],
      conflicts: [
        { column: "Qty Ordered", targets: ["quantity", "unit_price"] },
      ],
    };
    expect(startBlocker(shared, new Set(), LABELS, true)).toBe(
      "Qty Ordered fills both Quantity and Unit price; give each its own column.",
    );
  });
});

describe("mapping components", () => {
  it("shows an unmatched field's candidates and a matched field's sample value", () => {
    const columnMap = { po_number: "PO Number" };
    const rows = orderFields(
      PO_TARGETS.slice(2, 4),
      ["quantity"],
      new Set(Object.keys(columnMap)),
    );
    render(
      <ColumnMapper
        rows={rows}
        columns={COLUMNS}
        columnMap={columnMap}
        sample={[{ "PO Number": "PO-58812" }]}
        candidates={new Map([["quantity", ["Qty Ordered", "Qty Received"]]])}
        currencyDefault={null}
        baseCurrency="USD"
        invalidTargets={new Set()}
        readOnly={false}
        onPick={() => undefined}
      />,
    );

    const quantity = screen.getByRole("row", { name: /quantity/i });
    expect(within(quantity).getByLabelText("Map quantity")).toHaveDisplayValue(
      "Pick a column",
    );
    expect(
      within(quantity).getAllByText("Qty Ordered or Qty Received?")[0],
    ).toHaveClass("text-need");
    expect(
      within(screen.getByRole("row", { name: /po number/i })).getAllByText(
        "PO-58812",
      ),
    ).not.toHaveLength(0);
  });

  it("offers the tenant currency when the file has no currency column", () => {
    const onPick = vi.fn();
    render(
      <ColumnMapper
        rows={orderFields([target("currency")], ["currency"], new Set())}
        columns={COLUMNS}
        columnMap={{}}
        sample={[]}
        candidates={new Map()}
        currencyDefault={null}
        baseCurrency="USD"
        invalidTargets={new Set()}
        readOnly={false}
        onPick={onPick}
      />,
    );

    fireEvent.change(screen.getByLabelText("Map currency"), {
      target: { value: USE_DEFAULT },
    });
    expect(onPick).toHaveBeenCalledWith("currency", USE_DEFAULT);
    expect(
      screen.getByRole("option", { name: "Not in file, use USD" }),
    ).toBeInTheDocument();
  });

  it("heads each sample column with the field it fills, or asks to pick one", () => {
    render(
      <SamplePreview
        columns={["PO Number", "Qty Ordered", "Notes"]}
        sample={[{ "PO Number": "PO-1", "Qty Ordered": "400", Notes: "rush" }]}
        fieldsByColumn={new Map([["PO Number", ["PO number"]]])}
        pickColumns={new Set(["Qty Ordered"])}
      />,
    );
    const headers = screen.getAllByRole("columnheader");
    expect(headers[0]).toHaveTextContent("PO NumberPO number");
    expect(within(headers[1] as HTMLElement).getByText("pick one")).toHaveClass(
      "text-need",
    );
    expect(headers[2]).toHaveTextContent(/^Notes$/);
  });

  it("asks for the tax convention with nothing preselected", () => {
    const onChange = vi.fn();
    render(<TaxConventionChoice value={null} onChange={onChange} />);
    for (const radio of screen.getAllByRole("radio"))
      expect(radio).not.toBeChecked();

    fireEvent.click(screen.getByRole("radio", { name: /^exclusive\b/i }));
    expect(onChange).toHaveBeenCalledWith("exclusive");
    expect(
      screen.getByRole("radio", { name: /^per row\b/i }),
    ).toBeInTheDocument();
  });
});
