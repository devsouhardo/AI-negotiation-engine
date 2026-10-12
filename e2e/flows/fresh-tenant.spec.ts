import path from "node:path";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { Api, unique } from "../helpers/api";
import { deleteUser, outboxLink, testEmail } from "../helpers/auth";
import { env } from "../helpers/env";
import { DocumentsPage } from "./pages/documents";
import { MappingPage } from "./pages/mapping";

// #672: a tenant that starts empty (not the seed) imports a PO export, sees every supplier line wait in the
// "Unmapped supplier items" list with a "map this item" review item, maps both lines to one canonical item
// through the /items form, and then sees both suppliers' prices normalized side by side on that item.
// Nothing is created automatically: the canonical item exists only because the owner typed it (#228).
// The item is kept in litres while both suppliers price per bottle, so the second supplier normalizes only
// because picking the existing item also picks its confirmed pack (#759).
const CSV = path.resolve(import.meta.dirname, "fixtures", "fresh_tenant_po.csv");
const FIRST = "Olive oil extra virgin 1l";
const SECOND = "Extra virgin olive oil 1 litre";

type Unmapped = { id: string; description: string; review_item_id: string | null };
type Review = { id: string; kind: string; subject_type: string; subject_id: string; status: string };
type Items = { items: Array<{ id: string; name: string }> };
type History = { observations: Array<{ supplier: { name: string }; normalization_status: string }> };

function apiFor(page: Page): Api {
  return new Api(() => page.evaluate(async () => ((await (await fetch("/api/auth/token")).json()) as { token: string }).token));
}

test.describe("fresh tenant", () => {
  test("an empty tenant imports, maps its items and reaches a cross-supplier price view", async ({ browser }) => {
    const email = testEmail(unique("fresh"));
    const context = await browser.newContext({ baseURL: env.webUrl });
    try {
      const page = await context.newPage();
      const api = apiFor(page);

      await test.step("sign up and provision a brand-new tenant", async () => {
        await page.goto("/sign-up");
        await page.getByLabel("Name", { exact: true }).fill("E2E Fresh Owner");
        await page.getByLabel("Email", { exact: true }).fill(email);
        await page.getByLabel("Password", { exact: true }).fill(`Pw-${unique("x")}-9!`);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/verify/);
        await page.goto(await outboxLink(email, "verification"));
        await page.getByRole("link", { name: "Create organization" }).click();
        await page.getByLabel(/organization name/i).fill(unique("E2E Fresh"));
        await page.getByRole("button", { name: /create/i }).click();
        await page.getByTestId("provision-tenant").waitFor();
        await page.getByLabel(/base currency/i).selectOption("USD");
        await page.getByRole("button", { name: "Set up organization" }).click();
        await expect(page.getByTestId("app-shell")).toBeVisible();
      });

      await test.step("import a PO export into the empty tenant", async () => {
        const documents = new DocumentsPage(page);
        const mapping = new MappingPage(page);
        await documents.goto();
        await documents.upload(CSV);
        await documents.waitForMapRedirect();
        await mapping.mapColumn("po_number", "PO Number");
        await mapping.mapColumn("ordered_at", "Order Date");
        await mapping.mapColumn("supplier_name", "Vendor");
        await mapping.mapColumn("description", "Description");
        await mapping.mapColumn("quantity", "Qty");
        await mapping.mapColumn("unit_price", "Rate");
        await mapping.mapColumn("currency", "Currency");
        await mapping.chooseTaxConvention("exclusive");
        await mapping.setMappingName(unique("fresh-po"));
        await mapping.startImport();
        // Import, then matching and normalization, all drain here.
        await api.runJobs();
        await api.runJobs();
      });

      await test.step("both lines wait unmapped, each with a 'map this item' review item", async () => {
        const unmapped = await api.json<Unmapped[]>("GET", "/catalog-items/unmapped");
        expect(unmapped.map((row) => row.description).sort()).toEqual([SECOND, FIRST].sort());
        expect(unmapped.every((row) => row.review_item_id !== null)).toBe(true);
        const review = await api.json<Review[]>("GET", "/review?kind=item_match");
        expect(review.filter((r) => r.status === "open" && r.subject_type === "catalog_item")).toHaveLength(2);

        await page.goto("/review");
        await expect(page.getByRole("link", { name: "Map this item" }).first()).toBeVisible();
      });

      await test.step("map the first line by creating a canonical item, the second by picking it", async () => {
        await page.goto("/items");
        await expect(page.getByRole("heading", { name: "Unmapped supplier items (2)" })).toBeVisible();
        const first = page.getByRole("form", { name: `Map ${FIRST}` });
        await first.getByLabel(`Canonical item for ${FIRST}`).selectOption({ label: "Create a new canonical item" });
        await first.getByLabel(`New item name for ${FIRST}`).fill("Olive oil, extra virgin");
        await first.getByLabel(`Base unit for ${FIRST}`).fill("l");
        await first.getByLabel(`Pack name for ${FIRST}`).fill("1 l bottle");
        await first.getByLabel(`Units per pack for ${FIRST}`).fill("1");
        await first.getByRole("button", { name: "Map" }).click();
        await expect(page.getByRole("heading", { name: "Unmapped supplier items (1)" })).toBeVisible();

        const second = page.getByRole("form", { name: `Map ${SECOND}` });
        await second.getByLabel(`Canonical item for ${SECOND}`).selectOption({ label: "Olive oil, extra virgin" });
        await expect(second.getByLabel(`Pack for ${SECOND}`).locator("option:checked")).toHaveText("1 l bottle (1 l)");
        await second.getByRole("button", { name: "Map" }).click();
        await expect(page.getByRole("heading", { name: /Unmapped supplier items/ })).toHaveCount(0);
        await api.runJobs();
      });

      await test.step("the mapping review items resolved and both suppliers' prices compare on one item", async () => {
        const review = await api.json<Review[]>("GET", "/review?kind=item_match");
        expect(review.filter((r) => r.status === "open")).toHaveLength(0);
        const packs = await api.json<Review[]>("GET", "/review?kind=pack_unresolved");
        expect(packs.filter((r) => r.status === "open")).toHaveLength(0);
        const items = await api.json<Items>("GET", "/items?limit=50&offset=0");
        const item = items.items.find((candidate) => candidate.name === "Olive oil, extra virgin");
        if (item === undefined) throw new Error("The mapped canonical item was not created");
        const history = await api.json<History>("GET", `/items/${item.id}/price-history?limit=50&offset=0`);
        expect(history.observations.map((o) => o.supplier.name).sort()).toEqual(["Coast Pantry Supply", "Fresh Olive Traders"]);
        expect(history.observations.every((o) => o.normalization_status === "normalized")).toBe(true);

        await page.goto(`/items/${item.id}`);
        await expect(page.getByText("Fresh Olive Traders").first()).toBeVisible();
        await expect(page.getByText("Coast Pantry Supply").first()).toBeVisible();
      });
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });
});
