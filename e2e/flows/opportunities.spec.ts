import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: confidence rules and actions. Contract for issue 98; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("opportunities", () => {
  test.fixme(true, "implemented by issue 98");

  test("unverified rows never show a number, verified rows do", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/opportunities'); await expect(buyer.getByRole('row',{name:/Sanitizer/})).toContainText('not shown'); await expect(buyer.getByRole('row',{name:/Nitrile gloves M: Meridian/})).toContainText('3,840');
  });

  test("evidence chain ends with the deterministic calculation", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/opportunities'); await buyer.getByRole('row',{name:/Nitrile gloves M: Meridian/}).click(); await expect(buyer.getByTestId('evidence-chain')).toContainText('x 120,000 = 3,840');
  });

  test("dismiss requires a reason and is audited", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/opportunities'); await buyer.getByRole('row',{name:/Crestline: 2% early/}).click(); await buyer.getByRole('button',{name:/dismiss/i}).click(); await expect(buyer.getByRole('button',{name:/confirm dismiss/i})).toBeDisabled(); await buyer.getByLabel(/reason/i).fill('finance declined'); await buyer.getByRole('button',{name:/confirm dismiss/i}).click(); const a = await buyerApi.json<{items:unknown[]}>('GET','/activity/audit?action=opportunity.dismissed'); expect(a.items.length).toBeGreaterThan(0);
  });

  test("no pallet opportunity exists, only a review item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    const o = await buyerApi.json<{items:Array<{title:string}>}>('GET','/opportunities'); expect(o.items.some(x=>/pallet/i.test(x.title))).toBe(false);
  });

});
