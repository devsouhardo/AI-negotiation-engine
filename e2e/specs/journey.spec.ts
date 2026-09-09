import { readFile } from "node:fs/promises";
import path from "node:path";
import { test, expect } from "../fixtures";
import { ingestEmail } from "../helpers/api";

// The whole product on the seeded stack, asserting the numbers from the product mock at every step.
// Implemented by issue 143; the steps below are the contract. Marked fixme until the screens it drives exist.
const FIXTURES = path.resolve(import.meta.dirname, "..", "fixtures", "files");

test.describe("full journey", () => {
  test.fixme(true, "implemented by issue 143 once the negotiation and savings screens exist");

  test("from CSV import to realized savings", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    allow(409, /\/negotiations\/.*\/submit$/); // the deliberate blocked-draft submit

    await test.step("import the NetSuite export: 1,240 rows, 3 rejected", async () => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles(path.join(FIXTURES, "netsuite_po_export_aug.csv"));
      await buyer.waitForURL(/\/documents\/.*\/map/);
      for (const [col, target] of [["Vendor Name", "supplier.name"], ["Item", "catalog_item.sku"], ["Rate", "price_observation.price"], ["Units", "item_pack.unit"], ["Currency", "price_observation.ccy"]] as const) {
        await buyer.getByTestId(`map-${col}`).selectOption(target);
      }
      await buyer.getByLabel(/exclusive/i).check();
      await buyer.getByRole("button", { name: /start import/i }).click();
      await buyerApi.runJobs();
      await expect(buyer.getByTestId("import-counts")).toContainText("1,240");
      await expect(buyer.getByTestId("import-counts")).toContainText("3 rejected");
    });

    await test.step("upload the Meridian quote and see it extracted", async () => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles(path.join(FIXTURES, "quote_meridian.pdf"));
      await buyerApi.runJobs();
      await expect(buyer.getByRole("row", { name: /Meridian_Quote/ })).toContainText("Extracted");
    });

    await test.step("resolve the pallet pack in review", async () => {
      await buyer.goto("/review");
      await buyer.getByRole("row", { name: /stack/ }).getByRole("button", { name: /confirm/i }).click();
      await buyerApi.runJobs();
    });

    await test.step("comparison shows 0.480, 0.488, Crestline blocked then 0.470 after confirming the case pack", async () => {
      await buyer.goto("/compare?rfq=RFQ-2031");
      await expect(buyer.getByRole("row", { name: /Apex/ })).toContainText("0.480");
      await expect(buyer.getByRole("row", { name: /Meridian/ })).toContainText("0.488");
      await expect(buyer.getByRole("row", { name: /Crestline/ })).toContainText("Blocked");
      await expect(buyer.getByRole("row", { name: /Delta/ })).toContainText("Blocked");
      await buyer.getByLabel(/ItemPack: 1 case = 10 boxes/).check();
      await buyerApi.runJobs();
      await expect(buyer.getByRole("row", { name: /Crestline/ })).toContainText("0.470");
    });

    await test.step("opportunities: gloves verified at 3,840, sanitizer shows no number", async () => {
      await buyer.goto("/opportunities");
      await expect(buyer.getByRole("row", { name: /Nitrile gloves M: Meridian/ })).toContainText("3,840");
      await expect(buyer.getByRole("row", { name: /Sanitizer 5L/ })).toContainText("not shown");
    });

    let negotiationUrl = "";
    await test.step("start the negotiation, set target, draft, get blocked, fix, submit", async () => {
      await buyer.getByRole("row", { name: /Nitrile gloves M: Meridian/ }).click();
      await buyer.getByRole("button", { name: /start negotiation/i }).click();
      await buyer.waitForURL(/\/negotiations\//);
      negotiationUrl = buyer.url();
      await buyer.getByRole("button", { name: /set target/i }).click();
      await buyer.getByRole("button", { name: /draft ask/i }).click();
      await buyerApi.runJobs();
      await buyer.getByRole("button", { name: /fabricated number/i }).click();
      await expect(buyer.getByTestId("claim-blocked")).toBeVisible();
      await expect(buyer.getByRole("button", { name: /submit for approval/i })).toBeDisabled();
      await buyer.getByRole("button", { name: /remove unsourced claim/i }).click();
      await buyer.getByRole("button", { name: /submit for approval/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("WAITING_APPROVAL");
    });

    await test.step("admin approves, buyer marks sent", async () => {
      await admin.goto("/approvals");
      await admin.getByRole("row", { name: /Meridian at 0.455/ }).getByRole("button", { name: /^approve$/i }).click();
      await buyer.goto(negotiationUrl);
      await buyer.getByRole("button", { name: /mark sent/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("SENT");
    });

    await test.step("supplier counters at 0.468, reassess, accept, close to agreed 6,240", async () => {
      const res = await ingestEmail(await readFile(path.join(FIXTURES, "reply_counter_0468.eml")));
      expect(res.status).toBe(201);
      await buyerApi.runJobs();
      await buyer.reload();
      await expect(buyer.getByTestId("state-current")).toHaveText("COUNTER");
      await buyer.getByRole("button", { name: /reassess/i }).click();
      await buyer.getByRole("button", { name: /accept counter/i }).click();
      await buyer.getByRole("button", { name: /close and record/i }).click();
      await buyer.goto("/savings");
      await expect(buyer.getByRole("row", { name: /Nitrile gloves/ })).toContainText("6,240");
      await expect(buyer.getByRole("row", { name: /Nitrile gloves/ })).toContainText("Agreed");
    });

    await test.step("the next invoice at 0.468 realizes the saving", async () => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles(path.join(FIXTURES, "invoice_9012_meridian.pdf"));
      await adminApi.runJobs();
      await buyer.goto("/savings");
      await expect(buyer.getByRole("row", { name: /Nitrile gloves/ })).toContainText("Realized");
    });
  });
});
