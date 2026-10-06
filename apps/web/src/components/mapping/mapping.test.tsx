import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import type { ReactElement } from "react";
import { describe, expect, it } from "vitest";

import { ColumnMapper } from "./ColumnMapper";
import { TaxConventionChoice, type TaxConvention } from "./TaxConventionChoice";

type HarnessProps = {
  initialMap?: Record<string, string>;
  initialTax?: TaxConvention | null;
  suggested?: boolean;
};

function MappingHarness({
  initialMap = {},
  initialTax = "exclusive",
  suggested = false,
}: HarnessProps): ReactElement {
  const [columnMap, setColumnMap] = useState(initialMap);
  const [taxConvention, setTaxConvention] = useState<TaxConvention | null>(
    initialTax,
  );
  const requiredTargets = new Set(["supplier_name", "unit_price"]);
  const ready =
    taxConvention !== null &&
    [...requiredTargets].every((target) => columnMap[target] !== undefined);

  return (
    <>
      <ColumnMapper
        columns={["Supplier", "Rate"]}
        targets={["supplier_name", "unit_price"]}
        requiredTargets={requiredTargets}
        columnMap={columnMap}
        suggested={suggested}
        onChange={setColumnMap}
      />
      <TaxConventionChoice value={taxConvention} onChange={setTaxConvention} />
      <button type="button" disabled={!ready}>
        Start import
      </button>
    </>
  );
}

describe("mapping controls", () => {
  it("start disabled until required targets mapped", () => {
    render(<MappingHarness />);
    const start = screen.getByRole("button", { name: "Start import" });
    expect(start).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Map supplier_name"), {
      target: { value: "Supplier" },
    });
    expect(start).toBeDisabled();

    fireEvent.change(screen.getByLabelText("Map unit_price"), {
      target: { value: "Rate" },
    });
    expect(start).toBeEnabled();
  });

  it("marks both targets of a shared value column invalid", () => {
    render(
      <ColumnMapper
        columns={["Qty", "Rate"]}
        targets={["quantity", "unit_price"]}
        requiredTargets={["quantity", "unit_price"]}
        columnMap={{ quantity: "Qty", unit_price: "Qty" }}
        invalidTargets={new Set(["quantity", "unit_price"])}
        onChange={() => undefined}
      />,
    );

    expect(screen.getByLabelText("Map quantity")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
    expect(screen.getByLabelText("Map unit_price")).toHaveAttribute(
      "aria-invalid",
      "true",
    );
  });

  it("tax convention must be chosen explicitly", () => {
    render(
      <MappingHarness
        initialMap={{ supplier_name: "Supplier", unit_price: "Rate" }}
        initialTax={null}
      />,
    );
    expect(screen.getByRole("button", { name: "Start import" })).toBeDisabled();
    for (const radio of screen.getAllByRole("radio")) {
      expect(radio).not.toBeChecked();
    }

    fireEvent.click(screen.getByRole("radio", { name: /exclusive/i }));
    expect(screen.getByRole("button", { name: "Start import" })).toBeEnabled();
  });

  it("suggested mappings marked until confirmed", () => {
    render(
      <MappingHarness
        initialMap={{ supplier_name: "Supplier", unit_price: "Rate" }}
        suggested
      />,
    );
    expect(screen.getByText("suggested")).toBeInTheDocument();
  });

  it("saved mapping applied when columns match", () => {
    render(
      <MappingHarness
        initialMap={{ supplier_name: "Supplier", unit_price: "Rate" }}
        suggested
      />,
    );
    expect(screen.getByLabelText("Map supplier_name")).toHaveValue("Supplier");
    expect(screen.getByLabelText("Map unit_price")).toHaveValue("Rate");
  });
});
