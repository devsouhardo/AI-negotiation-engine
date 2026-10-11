import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { components } from "@/api/types";
import { PackList } from "./PackList";
import { Sparkline } from "./Sparkline";
import { ObservationPrice } from "@/routes/items.$id";

type ItemPack = components["schemas"]["ItemPackOut"];
type Observation = components["schemas"]["PriceHistoryObservation"];

const pack: ItemPack = {
  canonical_item_id: "11111111-1111-7111-8111-111111111111",
  confirmed: false,
  confirmed_at: null,
  confirmed_by: null,
  created_at: "2026-09-01T00:00:00Z",
  id: "22222222-2222-7222-8222-222222222222",
  pack_name: "case",
  tenant_id: "33333333-3333-7333-8333-333333333333",
  units_per_pack: null,
  updated_at: "2026-09-01T00:00:00Z",
};

const blockedObservation: Observation = {
  confidence: null,
  currency: "USD",
  id: "44444444-4444-7444-8444-444444444444",
  incoterm: "DAP",
  normalization_status: "unresolved",
  normalized_unit_price: null,
  observed_at: "2026-09-05T00:00:00Z",
  pack: null,
  quoted_price: "470.00",
  quoted_unit: "case",
  site: null,
  source_ref: "55555555-5555-7555-8555-555555555555",
  source_type: "quote",
  supplier: {
    id: "66666666-6666-7666-8666-666666666666",
    name: "Crestline Distribution",
  },
  tax_included: false,
  unresolved_reasons: ["pack_unconfirmed", "tax_unknown"],
};

describe("item controls", () => {
  it("sparkline points scale to min max", () => {
    render(<Sparkline values={[0, 5, 10]} />);

    const line = screen.getByTestId("sparkline").querySelector("polyline");
    expect(line).not.toBeNull();
    expect(line).toHaveAttribute("points", "0,22 55,12 110,2");
    expect(line).toHaveAttribute("stroke-width", "2");
  });

  it("an unconfirmed pack is held in a list and needs a person where it can be confirmed", () => {
    const reason = "Size unknown, so its prices are not compared.";
    const { rerender } = render(<PackList baseUnit="each" packs={[pack]} />);
    expect(screen.getByText(reason)).toHaveAttribute("data-tone", "bad");
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();

    rerender(<PackList baseUnit="each" packs={[pack]} onConfirm={() => undefined} />);
    expect(screen.getByText(reason)).toHaveAttribute("data-tone", "need");
    expect(screen.getByRole("button", { name: "Confirm" })).toBeDisabled();
    expect(screen.getByLabelText("Units per pack for case")).toBeInTheDocument();
  });

  it("blocked observation shows its reasons in words, not a number or a code", () => {
    render(<ObservationPrice observation={blockedObservation} />);

    expect(screen.getByText("blocked")).toHaveAttribute("data-tone", "bad");
    expect(
      screen.getByText(
        "The pack size is not confirmed. It is unclear whether the price includes tax.",
      ),
    ).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("pack_unconfirmed");
    expect(screen.queryByText("470.00")).not.toBeInTheDocument();
  });
});
