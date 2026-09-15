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

    const pack = buyer.getByLabel(
      /ItemPack: 1 case = 10 boxes = 1,000 each/,
    );
    await expect(pack).not.toBeChecked();
    await pack.check();
    await expect(pack).toBeChecked();
    await buyerApi.runJobs();
    await buyer.reload();

    await expect(buyer.getByTestId("best-row")).toContainText(
      "Crestline Distribution",
    );
    await expect(
      buyer.getByTestId("best-row").getByTestId("best-landed-price"),
    ).toHaveText("0.470");
  });
});
