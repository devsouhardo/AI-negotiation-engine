import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: limits and autonomy. Contract for issue 115; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("policy", () => {
  test.fixme(true, "implemented by issue 115");

  test("lowering max concession to 5 shows the open draft failing policy", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/policy'); await admin.getByLabel(/max price concession/i).fill('5'); await expect(admin.getByTestId('draft-impact')).toContainText('concession_exceeds_limit');
  });

  test("level 3 is disabled without the gates flag", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/policy'); await expect(admin.getByRole('button',{name:'3'})).toBeDisabled();
  });

  test("buyer sees policy read-only", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/policy'); await expect(buyer.getByRole('button',{name:/save/i})).toHaveCount(0);
  });

});
