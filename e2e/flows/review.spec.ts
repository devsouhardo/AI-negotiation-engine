import { test, expect } from "../fixtures";

test.describe("review queue", () => {
  test("resolves the seeded pallet pack item and the comparison shows Crestline comparable", async ({
    buyer,
    buyerApi,
  }) => {
    await buyer.goto("/review");

    const palletRow = buyer.getByRole("row", { name: /pallet|case/i }).first();
    await expect(palletRow).toBeVisible();
    await palletRow.getByLabel("Units per pack").fill("10");
    await palletRow.getByRole("button", { name: "Confirm pack" }).click();
    await expect(palletRow).toBeHidden();

    await buyerApi.runJobs();
    await buyer.goto("/compare?rfq=RFQ-2031");
    await expect(buyer.getByRole("row", { name: /Crestline/ })).toContainText(
      "0.470",
    );
  });
});
