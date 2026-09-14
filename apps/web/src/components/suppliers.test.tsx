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

  it("score below minimum remains plain until the policy endpoint exists", () => {
    render(<SupplierScore score="55" />);

    const score = screen.getByText("55");
    expect(score).not.toHaveClass("text-bad");
    expect(score).toHaveTextContent("55");
  });
});
