import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: upload, mapping, import status, rejected rows. Contract for issue 49; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("documents-import", () => {
  test.fixme(true, "implemented by issue 49");

  test("upload a CSV, map columns, confirm tax, import, download rejected rows", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/documents'); await buyer.getByTestId('upload').setInputFiles('fixtures/files/netsuite_po_export_aug.csv'); await buyer.waitForURL(/\/map/); await expect(buyer.getByRole('button',{name:/start import/i})).toBeDisabled(); /* required targets unmapped */ // map required targets then choose exclusive, start, runJobs, assert counts and the rejected.csv link
    await buyerApi.runJobs();
  });

  test("re-importing the same file is a no-op", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // second import of the identical file: inserted 0, updated 0, skipped 1,240
  });

  test("quarantined email row links to its review item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/documents?status=quarantined'); await buyer.getByRole('row').first().getByRole('link',{name:/review/i}).click(); await buyer.waitForURL(/\/review/);
  });

});
