import { formatPrice } from "../../apps/web/src/lib/format";
import { test, expect } from "../fixtures";

test.describe("compare", () => {
  test("seed RFQ-2031 shows 0.480, 0.488, blocked Crestline and Delta; confirm pack makes Crestline best at 0.470", async ({
    buyer,
    buyerApi,
  }) => {
    const rfqs = await buyerApi.json<{
      items: Array<{ id: string; title: string }>;
    }>("GET", "/rfqs");
    const rfq = rfqs.items.find((candidate) =>
      candidate.title.startsWith("RFQ-2031"),
    );
    if (rfq === undefined) throw new Error("Seed RFQ-2031 was not found");

    await buyer.goto(`/compare?rfqId=${rfq.id}`);
    const table = buyer.getByTestId("compare-table");
    await expect(
      table.getByRole("row", { name: /Apex Packaging Co/ }),
    ).toContainText("0.480");
    await expect(
      table.getByRole("row", { name: /Meridian Supplies/ }),
    ).toContainText("0.488");
    await expect(
      table.getByRole("row", { name: /Crestline Distribution/ }),
    ).toContainText("pack_unresolved");
    await expect(
      table.getByRole("row", { name: /Delta Gloves GmbH/ }),
    ).toContainText("tier_incompatible");

    const pack = buyer.getByLabel("ItemPack: 1 case = 1,000 each (confirm)");
    await expect(pack).not.toBeChecked();
    // The checkbox ticks optimistically before POST /packs/{id}/confirm lands; the
    // confirm is what enqueues renormalization, so drain the worker only after it.
    const confirmed = buyer.waitForResponse(
      (response) =>
        /\/packs\/[^/]+\/confirm$/.test(response.url()) &&
        response.request().method() === "POST",
    );
    await pack.check();
    expect((await confirmed).ok()).toBe(true);
    await expect(pack).toBeChecked();
    await buyerApi.runJobs();
    await buyer.reload();

    await expect(buyer.getByTestId("best-row")).toContainText(
      "Crestline Distribution",
    );
    await expect(
      buyer.getByTestId("best-row").getByTestId("best-landed-price"),
    ).toHaveText("0.470");

    // The API's own record agrees with the screen on the best row.
    const comparison = await buyerApi.json<{
      best: {
        supplier: { name: string };
        normalized: { landed_unit_price: string } | null;
      } | null;
    }>("GET", `/compare?rfq_id=${rfq.id}`);
    expect(comparison.best?.supplier.name).toBe("Crestline Distribution");
    expect(formatPrice(comparison.best?.normalized?.landed_unit_price ?? null)).toBe("0.470");
  });

  test("a non-gloves item renders its own packs and base unit", async ({
    buyer,
    buyerApi,
  }) => {
    const items = await buyerApi.json<{
      items: Array<{ id: string; name: string }>;
    }>("GET", "/items?limit=200");
    const item = items.items.find(
      (candidate) => candidate.name === "Hand sanitizer 5L",
    );
    if (item === undefined) throw new Error("Seed hand sanitizer was not found");

    await buyer.goto(`/compare?itemId=${item.id}`);
    await expect(
      buyer.getByLabel("ItemPack: 1 case = 20 L (confirm)"),
    ).toBeVisible();
    await expect(
      buyer.getByLabel("ItemPack: 1 drum = 5 L (confirm)"),
    ).toBeVisible();
    await expect(buyer.getByLabel(/Normalized view \(per L,/)).toBeVisible();
    await expect(buyer.getByText(/Baseline .* \/L /)).toBeVisible();
    await expect(buyer.getByText(/1,000 each|10 boxes/)).toHaveCount(0);
  });
});
