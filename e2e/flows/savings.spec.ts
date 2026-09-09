import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: four stages, never a total. Contract for issue 121; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("savings", () => {
  test.fixme(true, "implemented by issue 121");

  test("summary shows the four seeded figures and no total", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/savings'); for (const n of ['48,200','31,400','12,900','6,150']) await expect(buyer.getByText(n)).toBeVisible(); await expect(buyer.getByText(/total/i)).toHaveCount(0);
  });

  test("events table shows SE-77 realized with its invoice reference", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/savings'); await expect(buyer.getByRole('row',{name:/Stretch film/})).toContainText('INV-8930');
  });

  test("the API forbids setting realized manually", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await adminApi.expectProblem('PATCH','/savings/events/SE-77',422,{realized_price:'1'});
  });

});
