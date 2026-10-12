import { test, expect } from "../fixtures";
import { unique, type Api } from "../helpers/api";

type Supplier = { id: string; name: string; do_not_cite: boolean };
type Pack = {
  id: string;
  confirmed: boolean;
  units_per_pack: string | null;
  pack_name: string;
};
type Item = { id: string; name: string; packs: Pack[] };
type HistoryObservation = {
  id: string;
  supplier: { name: string };
  normalization_status: string;
  normalized_unit_price: string | null;
  unresolved_reasons: string[];
};
type PriceHistory = {
  observations: HistoryObservation[];
  monthly: Array<{ month: string; median: string }>;
};

// Flow: supplier and item intelligence, do-not-cite, packs, and price history (catalog rows
// "Supplier CRUD, do-not-cite" and "Items, packs, price history"). Tests run in order on one seeded
// tenant: the blocked Crestline observation added in one test is resolved by the pack confirmation after it.
test.describe("suppliers-items", () => {
  async function supplierNamed(api: Api, prefix: string): Promise<Supplier> {
    const suppliers = await api.json<{ items: Supplier[] }>("GET", "/suppliers");
    const supplier = suppliers.items.find((s) => s.name.startsWith(prefix));
    if (supplier === undefined) throw new Error(`Seeded supplier ${prefix} was not found`);
    return supplier;
  }

  async function gloves(api: Api): Promise<Item> {
    const items = await api.json<{ items: Item[] }>("GET", "/items");
    const item = items.items.find((i) => i.name.toLowerCase().includes("nitrile gloves"));
    if (item === undefined) throw new Error("Seeded nitrile gloves item was not found");
    return item;
  }

  // The seed carries no unresolved price observation, so this records Crestline's per-case quote
  // (SQ-2031-C, 470.00 / case) against the unconfirmed gloves case pack, then maps a Crestline SKU to
  // that pack, which queues the item's normalization. Returns the observation id.
  async function blockedCrestlineQuote(api: Api, item: Item): Promise<string> {
    const casePack = item.packs.find((pack) => pack.pack_name === "case" && !pack.confirmed);
    if (casePack === undefined) throw new Error("Seeded unconfirmed gloves case pack was not found");
    const crestline = await supplierNamed(api, "Crestline");
    const quotes = await api.json<{
      items: Array<{ reference: string; lines: Array<{ id: string; quoted_price: string }> }>;
    }>("GET", "/quotes");
    const quoteLine = quotes.items.find((q) => q.reference === "SQ-2031-C")?.lines[0];
    if (quoteLine === undefined) throw new Error("Seeded Crestline quote SQ-2031-C was not found");
    const observation = await api.json<{ id: string }>("POST", "/price-observations", {
      canonical_item_id: item.id,
      supplier_id: crestline.id,
      source_type: "quote",
      source_id: quoteLine.id,
      observed_at: "2026-09-05T00:00:00Z",
      quoted_price: quoteLine.quoted_price,
      quoted_unit: "case",
      item_pack_id: casePack.id,
      quantity: "10",
      currency: "USD",
      tax_included: false,
      tax_rate: "0",
      freight_amount: "0",
    });
    await api.json("POST", "/catalog-items", {
      supplier_id: crestline.id,
      supplier_sku: unique("CRS-GLOVE"),
      description: "Nitrile gloves, medium, case",
      canonical_item_id: item.id,
      item_pack_id: casePack.id,
    });
    return observation.id;
  }

  // Drains the job queue and reads the observation back from the item's price history once it reaches
  // `status`. Polled because the dev stack also runs a worker, and a job it claims in the same instant
  // can still be running when POST /testing/run-jobs returns.
  async function observationAfterJobs(
    api: Api,
    itemId: string,
    observationId: string,
    status: string,
  ): Promise<HistoryObservation> {
    let observation: HistoryObservation | undefined;
    await expect
      .poll(
        async () => {
          await api.runJobs();
          const history = await api.json<PriceHistory>(
            "GET",
            `/items/${itemId}/price-history?limit=100&offset=0`,
          );
          observation = history.observations.find((o) => o.id === observationId);
          return observation?.normalization_status;
        },
        { timeout: 10_000 },
      )
      .toBe(status);
    if (observation === undefined) throw new Error(`Observation ${observationId} was not found`);
    return observation;
  }

  test("creates a supplier and rejects a duplicate name with 409", async ({ buyer, buyerApi }) => {
    const name = unique("E2E Supplier");
    const created = await buyerApi.json<Supplier>("POST", "/suppliers", { name });
    expect(created.name).toBe(name);

    // The duplicate differs only in case and punctuation; the normalized name is the key.
    const problem = await buyerApi.expectProblem("POST", "/suppliers", 409, {
      name: name.toUpperCase().replaceAll("-", " "),
    });
    expect(problem.type).toContain("supplier_exists");
    expect(problem.detail).toContain(created.id);

    await buyer.goto("/suppliers");
    await buyer.getByLabel("Search suppliers").fill(name);
    await expect(buyer.getByRole("row", { name: new RegExp(name) })).toHaveCount(1);
    const listed = await buyerApi.json<{ items: Supplier[] }>(
      "GET",
      `/suppliers?q=${encodeURIComponent(name)}`,
    );
    expect(listed.items.map((s) => s.id)).toEqual([created.id]);
  });

  test("a supplier opens beside the list with its prices, and its link selects it", async ({ buyer, buyerApi }) => {
    const apex = await supplierNamed(buyerApi, "Apex");

    await buyer.goto("/suppliers");
    await buyer.getByRole("row", { name: /Apex Packaging/ }).getByRole("link").click();
    await expect(buyer).toHaveURL(new RegExp(`/suppliers/${apex.id}$`));
    await expect(buyer.getByRole("row", { name: /Apex Packaging/ })).toHaveAttribute("aria-current", "true");
    await expect(buyer.getByRole("heading", { name: apex.name, exact: true })).toBeVisible();
    await expect(buyer.getByText(/score · your minimum is \d+/)).toBeVisible();
    // The new supplier price read: each item's latest price, per unit as stored.
    const prices = buyer.getByRole("region", { name: `Prices from ${apex.name}` });
    await expect(prices.getByRole("row", { name: /Nitrile gloves/ })).toContainText(/0\.52\d? each/);
    await expect(buyer.getByRole("region", { name: "Documents" })).toBeVisible();

    // A deep link opens the same view with the supplier selected.
    await buyer.goto(`/suppliers/${apex.id}`);
    await expect(buyer.getByRole("row", { name: /Apex Packaging/ })).toHaveAttribute("aria-current", "true");
    await expect(buyer.getByRole("heading", { name: apex.name, exact: true })).toBeVisible();
  });

  test("admin toggles Apex do-not-cite", async ({ admin, adminApi }) => {
    const apex = await supplierNamed(adminApi, "Apex");

    await admin.goto(`/suppliers/${apex.id}`);
    const toggle = admin.getByRole("switch", { name: `Do not cite ${apex.name}` });
    await expect(toggle).toBeChecked({ checked: apex.do_not_cite });
    await expect(admin.getByText(/Admins can change it; each change is written to the audit log\./)).toBeVisible();
    // The switch shows the server's value: it flips only once the PATCH succeeds, so click and wait
    // for the new state rather than check()/uncheck().
    await toggle.click();
    await expect(toggle).toBeChecked({ checked: !apex.do_not_cite });
    const updated = await supplierNamed(adminApi, "Apex");
    expect(updated.do_not_cite).toBe(!apex.do_not_cite);
    // The list's Not cited marker follows the saved value.
    const row = admin.getByRole("row", { name: /Apex Packaging/ });
    if (updated.do_not_cite) await expect(row).toContainText("not cited");
    else await expect(row).not.toContainText("not cited");
  });

  test("buyer sees do-not-cite but cannot toggle it", async ({ buyer, buyerApi }) => {
    const apex = await supplierNamed(buyerApi, "Apex");

    await buyer.goto(`/suppliers/${apex.id}`);
    const toggle = buyer.getByRole("switch", { name: `Do not cite ${apex.name}` });
    await expect(toggle).toBeChecked({ checked: apex.do_not_cite });
    await expect(toggle).toBeDisabled();
    await expect(buyer.getByText(/Only an admin can change this\./)).toBeVisible();

    await buyerApi.expectProblem("PATCH", `/suppliers/${apex.id}`, 403, {
      do_not_cite: !apex.do_not_cite,
    });
    expect((await supplierNamed(buyerApi, "Apex")).do_not_cite).toBe(apex.do_not_cite);
  });

  test("an item opens beside the list and charts its monthly medians against the baseline", async ({
    buyer,
    buyerApi,
  }) => {
    const item = await gloves(buyerApi);
    const history = await buyerApi.json<PriceHistory>(
      "GET",
      `/items/${item.id}/price-history?limit=100&offset=0`,
    );
    // The seeded Apex invoices take gloves from 0.47 in February to 0.52 by September.
    expect(history.monthly.length).toBeGreaterThan(1);
    expect(history.monthly.at(-1)?.median).toBe("0.520000");

    await buyer.goto("/items");
    const listRow = buyer.getByRole("link", { name: new RegExp(`^${item.name}`) });
    // The list's trend plots the last eight monthly medians, one point each.
    const points = (
      await listRow
        .getByTestId("sparkline")
        .evaluate((svg) => svg.querySelector("polyline")?.getAttribute("points") ?? "")
    )
      .split(" ")
      .filter(Boolean);
    expect(points).toHaveLength(Math.min(history.monthly.length, 8));

    await listRow.click();
    await expect(buyer).toHaveURL(new RegExp(`/items/${item.id}$`));
    await expect(listRow).toHaveAttribute("aria-current", "page");
    const record = buyer.getByTestId("item-detail");
    await expect(record.getByRole("heading", { name: item.name })).toBeVisible();
    // The chart draws one bar per month (the last eight) and names the API's numbers.
    const chart = record.getByTestId("price-chart");
    await expect(chart.locator("rect")).toHaveCount(Math.min(history.monthly.length, 8));
    await expect(chart).toHaveAttribute("aria-label", /0\.520\. Baseline 0\.\d{3}\.$/);
  });

  test("blocked observation shows its reasons, not a number", async ({ buyer, adminApi }) => {
    const item = await gloves(adminApi);
    const observationId = await blockedCrestlineQuote(adminApi, item);

    const blocked = await observationAfterJobs(adminApi, item.id, observationId, "unresolved");
    expect(blocked.normalized_unit_price).toBeNull();
    expect(blocked.unresolved_reasons).toEqual(["pack_unconfirmed"]);

    await buyer.goto(`/items/${item.id}`);
    const row = buyer.getByTestId("item-detail").getByRole("row", { name: /Crestline/ });
    const cell = row.getByText("not compared", { exact: true });
    await expect(cell).toBeVisible();
    // The reason code reaches the screen as a sentence, never as the raw code.
    await expect(row).toContainText("The pack size is not confirmed.");
    await expect(row).not.toContainText("pack_unconfirmed");
    // The quoted price is shown as quoted; no per-unit number is derived while the pack is unresolved.
    await expect(row).not.toContainText("0.47");
  });

  test("confirms the gloves case pack and the blocked observation gets its number", async ({
    admin,
    adminApi,
  }) => {
    const item = await gloves(adminApi);
    const casePack = item.packs.find((pack) => pack.pack_name === "case" && !pack.confirmed);
    if (casePack === undefined) throw new Error("Seeded unconfirmed gloves case pack was not found");

    // A retry runs in a fresh worker on a fresh seed; record the blocked quote again in that case.
    const before = await adminApi.json<PriceHistory>(
      "GET",
      `/items/${item.id}/price-history?limit=100&offset=0`,
    );
    const crestlineObservationId =
      before.observations.find((o) => o.supplier.name.startsWith("Crestline"))?.id ??
      (await blockedCrestlineQuote(adminApi, item));

    await admin.goto(`/items/${item.id}`);
    const record = admin.getByTestId("item-detail");
    const units = record.getByLabel("Units per pack for case");
    // The field holds the size the pack was created with; a size nobody knew is typed here.
    if (casePack.units_per_pack === null) await units.fill("1000");
    else await expect(units).toHaveValue("1000");
    await record.getByRole("button", { name: "Confirm", exact: true }).click();
    await expect(record.getByText("case = 1,000 each")).toBeVisible();
    // An unconfirmed pack says whose prices it holds back; the line goes once the confirm lands.
    await expect(record.getByText("not confirmed", { exact: true })).toHaveCount(0);
    const updated = await adminApi.json<{ packs: Pack[] }>("GET", `/items/${item.id}`);
    expect(updated.packs.find((pack) => pack.id === casePack.id)?.confirmed).toBe(true);

    // Confirming queues the item's renormalization: Crestline's 470.00 per case of 1000 becomes 0.47.
    const resolved = await observationAfterJobs(
      adminApi,
      item.id,
      crestlineObservationId,
      "normalized",
    );
    expect(resolved.normalized_unit_price).toBe("0.470000");

    await admin.reload();
    const row = admin.getByTestId("item-detail").getByRole("row", { name: /Crestline/ });
    await expect(row.getByText("not compared", { exact: true })).toHaveCount(0);
    await expect(row).toContainText("0.47");
  });
});
