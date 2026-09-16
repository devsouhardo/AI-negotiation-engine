import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DoNotCiteToggle } from "./DoNotCiteToggle";
import { SupplierScore } from "@/routes/suppliers.index";

describe("supplier controls", () => {
  it("toggle disabled for buyer, enabled for admin", () => {
    const onBuyerChange = vi.fn();
    const onAdminChange = vi.fn();
    render(
      <>
        <DoNotCiteToggle
          checked
          disabled
          supplierName="Buyer supplier"
          onChange={onBuyerChange}
        />
        <DoNotCiteToggle
          checked
          supplierName="Admin supplier"
          onChange={onAdminChange}
        />
      </>,
    );

    const buyerToggle = screen.getByRole("checkbox", {
      name: "Do not cite Buyer supplier",
    });
    const adminToggle = screen.getByRole("checkbox", {
      name: "Do not cite Admin supplier",
    });
    expect(buyerToggle).toBeDisabled();
    expect(adminToggle).toBeEnabled();
  });

  it("score below the policy minimum is red, at or above it plain", () => {
    render(
      <>
        <SupplierScore score="55" minimum={60} />
        <SupplierScore score="60" minimum={60} />
        <SupplierScore score="55" />
      </>,
    );

    expect(screen.getByText("55", { selector: ".text-bad" })).toHaveAttribute(
      "title",
      "Below policy minimum 60",
    );
    expect(screen.getByText("60")).not.toHaveClass("text-bad");
    expect(screen.getAllByText("55")).toHaveLength(2);
  });
});
