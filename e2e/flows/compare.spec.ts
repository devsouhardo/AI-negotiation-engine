import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: raw versus normalized. Contract for issue 86; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("compare", () => {
  test.fixme(true, "implemented by issue 86");

  test("raw view shows the 87x trap, normalized view shows 0.480 and 0.488", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/compare?rfq=RFQ-2031'); await buyer.getByLabel(/normalized view/i).uncheck(); await expect(buyer.getByText(/47,450/)).toBeVisible(); await buyer.getByLabel(/normalized view/i).check(); await expect(buyer.getByRole('row',{name:/Meridian/})).toContainText('0.488');
  });

  test("blocked rows carry their reasons", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/compare?rfq=RFQ-2031'); await expect(buyer.getByRole('row',{name:/Delta/})).toContainText(/tier/i);
  });

  test("the API and the screen agree on the best landed price", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    const c = await buyerApi.json<{best:{supplier:string,landed_unit_price:string}}>('GET','/compare?rfq_id=RFQ-2031'); await buyer.goto('/compare?rfq=RFQ-2031'); await expect(buyer.getByTestId('best')).toContainText(c.best.landed_unit_price);
  });

});
