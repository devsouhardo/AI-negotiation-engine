import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: tenant settings and onboarding checklist. Contract for issue 24; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("setup", () => {
  test.fixme(true, "implemented by issue 24");

  test("admin edits base currency and retention and saves", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/setup'); await admin.getByLabel(/retention/i).fill('180'); await admin.getByRole('button',{name:/save/i}).click(); await expect(admin.getByTestId('saved')).toBeVisible(); const s = await adminApi.json<{retention_days:number}>('GET','/settings'); expect(s.retention_days).toBe(180);
  });

  test("region is locked once documents exist", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/setup'); await expect(admin.getByLabel(/region/i)).toBeDisabled(); await expect(admin.getByText(/cannot change after/i)).toBeVisible();
  });

  test("buyer sees settings read-only", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/setup'); await expect(buyer.getByRole('button',{name:/save/i})).toHaveCount(0);
  });

});
