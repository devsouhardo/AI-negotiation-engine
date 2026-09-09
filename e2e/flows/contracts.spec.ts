import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: constraints and alerts. Contract for issue 99; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("contracts", () => {
  test.fixme(true, "implemented by issue 99");

  test("Apex contract shows the 3% cap, confidentiality and the missed notice", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/contracts'); await buyer.getByRole('row',{name:/CON-11/}).click(); await expect(buyer.getByText(/3%/)).toBeVisible(); await expect(buyer.getByText(/do-not-cite/i)).toBeVisible(); await expect(buyer.getByText(/notice.*missed/i)).toBeVisible();
  });

  test("uploading a contract creates constraints with clause evidence", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/contracts'); await admin.getByTestId('upload').setInputFiles('fixtures/files/contract_apex.pdf'); await adminApi.runJobs(); await expect(admin.getByRole('row',{name:/Apex/}).last()).toContainText('constraints');
  });

});
