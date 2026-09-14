import { test, expect } from "../fixtures";

// Flow: supplier and item intelligence, do-not-cite, packs, and price history.
test.describe("suppliers-items", () => {
  test("toggles Apex do-not-cite as admin and confirms the gloves case pack", async ({
    admin,
    adminApi,
  }) => {
    const suppliers = await adminApi.json<{
      items: Array<{ id: string; name: string; do_not_cite: boolean }>;
    }>("GET", "/suppliers");
    const apex = suppliers.items.find((supplier) =>
      supplier.name.startsWith("Apex"),
    );
    expect(apex).toBeDefined();
    if (apex === undefined) return;

    await admin.goto("/suppliers");
    const apexRow = admin.getByRole("row", { name: /Apex/ });
    const toggle = apexRow.getByRole("checkbox");
    if (apex.do_not_cite) await toggle.uncheck();
    else await toggle.check();
    await expect(
      apexRow.getByText(/Audit note: applies to supplier-facing messages/),
    ).toBeVisible();
    const updatedSuppliers = await adminApi.json<{
      items: Array<{ id: string; do_not_cite: boolean }>;
    }>("GET", "/suppliers");
    expect(
      updatedSuppliers.items.find((supplier) => supplier.id === apex.id)
        ?.do_not_cite,
    ).toBe(!apex.do_not_cite);

    const items = await adminApi.json<{
      items: Array<{
        id: string;
        name: string;
        packs: Array<{
          id: string;
          confirmed: boolean;
          units_per_pack: string | null;
          pack_name: string;
        }>;
      }>;
    }>("GET", "/items");
    const gloves = items.items.find((item) =>
      item.name.toLowerCase().includes("nitrile gloves"),
    );
    expect(gloves).toBeDefined();
    if (gloves === undefined) return;
    const casePack = gloves.packs.find(
      (pack) => pack.pack_name === "case" && !pack.confirmed,
    );
    expect(casePack).toBeDefined();
    if (casePack === undefined) return;

    await admin.goto(`/items/${gloves.id}`);
    const blocked = admin
      .getByRole("row", { name: /Crestline/ })
      .getByText("blocked");
    await expect(blocked).toBeVisible();
    await expect(blocked).toHaveAttribute("title", /pack|tier|normalization/i);
    const units = admin.getByLabel("Units per pack for case");
    if (casePack.units_per_pack === null) await units.fill("1000");
    await admin.getByRole("button", { name: "Confirm" }).click();
    await expect(admin.getByText(/case = 1000/)).toBeVisible();
    const updatedItem = await adminApi.json<{
      packs: Array<{ id: string; confirmed: boolean }>;
    }>("GET", `/items/${gloves.id}`);
    expect(
      updatedItem.packs.find((pack) => pack.id === casePack.id)?.confirmed,
    ).toBe(true);
  });

  test("buyer sees do-not-cite but cannot toggle it", async ({ buyer }) => {
    await buyer.goto("/suppliers");
    await expect(
      buyer.getByRole("row", { name: /Apex/ }).getByRole("checkbox"),
    ).toBeDisabled();
  });
});
