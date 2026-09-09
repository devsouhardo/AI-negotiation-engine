import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: typed resolutions. Contract for issue 61; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("review-queue", () => {
  test.fixme(true, "implemented by issue 61");

  test("confirm a pack from the queue and see the comparison unblock", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/review'); await buyer.getByRole('row',{name:/case/}).getByRole('button',{name:/confirm/i}).click(); await buyerApi.runJobs(); await buyer.goto('/compare?rfq=RFQ-2031'); await expect(buyer.getByRole('row',{name:/Crestline/})).toContainText('0.470');
  });

  test("dismiss an item with a reason", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/review'); await buyer.getByRole('row').first().getByRole('button',{name:/dismiss/i}).click(); await buyer.getByLabel(/reason/i).fill('duplicate'); await buyer.getByRole('button',{name:/confirm/i}).click();
  });

  test("admin-audience items are hidden from buyers", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/review'); await expect(buyer.getByText(/notice window missed/i)).toHaveCount(0); await admin.goto('/review'); await expect(admin.getByText(/notice window missed/i)).toBeVisible();
  });

});
