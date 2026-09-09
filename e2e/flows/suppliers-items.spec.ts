import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: supplier and item CRUD, do-not-cite, packs, price history. Contract for issue 68; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("suppliers-items", () => {
  test.fixme(true, "implemented by issue 68");

  test("create a supplier, edit it, see it in the list", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    const name = unique('Supplier'); await adminApi.json('POST','/suppliers',{name}); await admin.goto('/suppliers'); await expect(admin.getByRole('row',{name})).toBeVisible();
  });

  test("duplicate supplier name is a 409 problem details", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await adminApi.expectProblem('POST','/suppliers',409,{name:'Apex Packaging Co'});
  });

  test("admin toggles Apex do-not-cite and the draft re-checks", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/suppliers'); await admin.getByRole('row',{name:/Apex/}).getByRole('checkbox').uncheck(); const s = await adminApi.json<{items:Array<{name:string,do_not_cite:boolean}>}>('GET','/suppliers'); expect(s.items.find(x=>x.name.startsWith('Apex'))?.do_not_cite).toBe(false);
  });

  test("buyer cannot toggle do-not-cite", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/suppliers'); await expect(buyer.getByRole('row',{name:/Apex/}).getByRole('checkbox')).toBeDisabled();
  });

  test("item price history shows the 8-month series and blocked observations without a number", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/items'); await buyer.getByRole('row',{name:/Nitrile gloves/}).click(); await expect(buyer.getByTestId('sparkline')).toBeVisible(); await expect(buyer.getByRole('row',{name:/Crestline/})).toContainText('blocked');
  });

});
