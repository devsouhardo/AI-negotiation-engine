import { test, expect } from "../fixtures";

type SavingsEvent = {
  id: string;
  item_name: string;
  status: string;
  evidence: { role: string; reference: string; date: string; href: string | null }[];
  realized_savings: string | null;
  baseline_price: string;
  found_price: string | null;
};

type SavingsSummary = Record<string, unknown> & {
  identified: string;
  asked: string;
  agreed: string;
  realized: string;
  counts: Record<"identified" | "asked" | "agreed" | "realized", number>;
};

const STAGES = [
  ["identified", "Identified"],
  ["asked", "Asked"],
  ["agreed", "Agreed"],
  ["realized", "Realized"],
] as const;

// Flow: savings (catalog row "Savings"). Tests run in order on one seeded tenant.
test.describe("savings", () => {
  // The seed has one realized event (SE-77, stretch film, 1,632/yr), the opportunity scan's
  // identified gloves event and the pending Bluepeak ask's asked event (October, outside Q3); it does
  // not carry the mock's quarter (48,200 / 31,400 / 12,900 / 6,150), so the figures and counts
  // asserted are the API's for Jul to Sep 2026, picked through the URL: the screen defaults to the
  // current quarter (#611).
  test("seed shows the four stage figures, no total, and SE-77 realized", async ({
    buyer,
    buyerApi,
  }) => {
    const events = await buyerApi.json<SavingsEvent[]>("GET", "/savings/events");
    const realizedStretchFilm = events.find(
      (event) =>
        /stretch film/i.test(event.item_name) && event.status === "realized",
    );
    if (realizedStretchFilm === undefined) {
      throw new Error("Seeded SE-77 realized event was not found");
    }
    const summary = await buyerApi.json<SavingsSummary>(
      "GET",
      "/savings/summary?from=2026-07-01&to=2026-09-30",
    );
    expect(Object.keys(summary).filter((key) => /total|net/i.test(key))).toEqual([]);
    expect(summary.realized).toBe(realizedStretchFilm.realized_savings);

    await buyer.goto("/savings?from=2026-07&to=2026-09");
    await expect(buyer.getByText(/a year · Jul to Sep 2026/)).toBeVisible();
    for (const [key, label] of STAGES) {
      const stage = buyer.getByTestId(`savings-stage-${key}`);
      await expect(stage).toContainText(label);
      // Each stage says how many savings it sums, from the API (#793).
      await expect(stage).toContainText(
        `${summary.counts[key]} ${summary.counts[key] === 1 ? "saving" : "savings"}`,
      );
      const shown = (await buyer.getByTestId(`savings-stage-${key}-amount`).textContent()) ?? "";
      expect(Number(shown.replace(/[^\d.]/g, "")), `${label} figure`).toBe(
        Number(summary[key]),
      );
    }
    await expect(buyer.getByTestId("savings-stage-realized-amount")).toContainText("1,632");
    await expect(buyer.getByText(/total/i)).toHaveCount(0);

    const row = buyer.getByTestId(`savings-event-row-${realizedStretchFilm.id}`);
    await expect(row).toContainText("Stretch film");
    await expect(row).toContainText("Realized");
    // Every evidence row is a named, dated link, never a raw id (#610).
    const realization = realizedStretchFilm.evidence.find(
      (evidence) => evidence.role === "realization",
    );
    if (realization?.href == null) {
      throw new Error("SE-77 has no linked realization evidence");
    }
    await expect(
      row.getByRole("link", { name: `${realization.reference} ${realization.date}` }),
    ).toHaveAttribute("href", realization.href);
    expect(realizedStretchFilm.evidence.map((evidence) => evidence.role)).toEqual([
      "baseline",
      "acceptance",
      "realization",
    ]);

    // Outside the period the event leaves the table with its figures (#611), and the empty
    // period says how many savings fall elsewhere (#793).
    await buyer.goto("/savings?from=2026-01&to=2026-03");
    await expect(buyer.getByText(/a year · Jan to Mar 2026/)).toBeVisible();
    await expect(row).toHaveCount(0);
    await expect(buyer.getByTestId("savings-stage-realized-amount")).not.toContainText("1,632");
    const empty = buyer.getByTestId("savings-empty");
    await expect(empty).toContainText("Nothing between Jan and Mar 2026.");
    await expect(empty).toContainText(/\d+ savings? falls? in other periods\./);
    await empty.getByRole("button", { name: "This quarter" }).click();
    await expect(buyer).not.toHaveURL(/from=2026-01/);
    await expect(buyer.getByRole("button", { name: "This quarter" }).first()).toHaveAttribute("aria-pressed", "true");
  });

  test("period presets pick their months and a backwards period errors on the field only", async ({
    buyer,
  }) => {
    await buyer.goto("/savings?from=2026-07&to=2026-09");
    await expect(buyer.getByText(/a year · Jul to Sep 2026/)).toBeVisible();

    await buyer.getByRole("button", { name: "This year" }).click();
    await expect(buyer).toHaveURL(/from=(\d{4})-01&to=\1-12/);
    await expect(buyer.getByRole("button", { name: "This year" })).toHaveAttribute("aria-pressed", "true");

    const shown = (await buyer.getByTestId("savings-stage-identified-amount").textContent()) ?? "";
    await buyer.getByLabel("From month").fill("2099-12");
    await expect(buyer.getByText("Pick a From month on or before the To month.")).toBeVisible();
    await expect(buyer.getByLabel("From month")).toHaveAttribute("aria-invalid", "true");
    // Nothing else moves: the figures already shown stay.
    await expect(buyer.getByTestId("savings-stage-identified-amount")).toHaveText(shown);
  });

  test("realized cannot be set through the API", async ({ buyer, adminApi }) => {
    const before = await adminApi.json<SavingsEvent[]>("GET", "/savings/events");
    const identified = before.find((event) => event.status === "identified");
    if (identified === undefined) {
      throw new Error("Seeded identified savings event was not found");
    }

    // Realized is written only by the invoice matcher (issue 116): there is no route that writes a
    // savings event, so both a direct PATCH and a create are refused with problem details.
    await adminApi.expectProblem("PATCH", `/savings/events/${identified.id}`, 404, {
      status: "realized",
      realized_price: "0.40",
      realized_savings: "1000",
    });
    await adminApi.expectProblem("POST", "/savings/events", 405, {
      item_id: identified.id,
      status: "realized",
    });

    const after = await adminApi.json<SavingsEvent[]>("GET", "/savings/events");
    const unchanged = after.find((event) => event.id === identified.id);
    expect(unchanged?.status).toBe("identified");
    expect(unchanged?.realized_savings).toBeNull();
    expect(after).toHaveLength(before.length);

    await buyer.goto("/savings");
    await expect(buyer.getByTestId(`savings-event-row-${identified.id}`)).toContainText(
      "Identified",
    );
  });

  test("an identified saving on a phone reads the move to the price it was found at", async ({ buyer, buyerApi }) => {
    // The seed's identified gloves event comes from a cheaper quote, so it carries that quote's price (#797).
    const events = await buyerApi.json<SavingsEvent[]>("GET", "/savings/events");
    const found = events.find((event) => event.status === "identified" && event.found_price !== null);
    if (found?.found_price == null) throw new Error("Seeded identified savings event has no found price");
    expect(Number(found.found_price)).toBeLessThan(Number(found.baseline_price));

    await buyer.setViewportSize({ width: 390, height: 844 });
    await buyer.goto("/savings");
    const move = `${Number(found.baseline_price).toFixed(3)} to ${Number(found.found_price).toFixed(3)}`;
    await expect(buyer.getByTestId(`savings-event-card-${found.id}`)).toContainText(`Identified`);
    await expect(buyer.getByTestId(`savings-event-card-${found.id}`)).toContainText(move);
  });
});
