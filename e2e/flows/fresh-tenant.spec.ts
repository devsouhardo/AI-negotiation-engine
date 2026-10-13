import path from "node:path";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { Api, unique } from "../helpers/api";
import { deleteUser, outboxLink, testEmail } from "../helpers/auth";
import { env } from "../helpers/env";
import { DocumentsPage } from "./pages/documents";
import { MappingPage } from "./pages/mapping";
import { ReviewPage } from "./pages/review";

// #672, #792: a tenant that starts empty (not the seed) imports a PO export, sees Items count both supplier
// lines as not matched, follows "Match in Check", answers one "Which of your items is this?" question per
// line, and then sees both suppliers' prices normalized side by side on that item.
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
  test("an empty tenant imports, matches its lines in Check and reaches a cross-supplier price view", async ({ browser }) => {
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
        await mapping.mapColumn("PO number", "PO Number");
        await mapping.mapColumn("Order date", "Order Date");
        await mapping.mapColumn("Supplier name", "Vendor");
        await mapping.mapColumn("Description", "Description");
        await mapping.mapColumn("Quantity", "Qty");
        await mapping.mapColumn("Unit price", "Rate");
        await mapping.mapColumn("Currency", "Currency");
        await mapping.chooseTaxConvention("exclusive");
        await mapping.setMappingName(unique("fresh-po"));
        await mapping.startImport();
        // Import, then matching and normalization, all drain here.
        await api.runJobs();
        await api.runJobs();
      });

      await test.step("both lines wait unmapped, each with an open item-match question", async () => {
        const unmapped = await api.json<Unmapped[]>("GET", "/catalog-items/unmapped");
        expect(unmapped.map((row) => row.description).sort()).toEqual([SECOND, FIRST].sort());
        expect(unmapped.every((row) => row.review_item_id !== null)).toBe(true);
        const review = await api.json<Review[]>("GET", "/review?kind=item_match");
        expect(review.filter((r) => r.status === "open" && r.subject_type === "catalog_item")).toHaveLength(2);
      });

      await test.step("Items counts the two lines and sends them to Check", async () => {
        await page.goto("/items");
        await expect(page.getByText("2 supplier lines are not matched to an item")).toBeVisible();
        await page.getByRole("link", { name: "Match in Check" }).click();
        await expect(page).toHaveURL(/\/review\?review_kind=item_match/);
        await expect(page.getByText(/Showing item match questions/)).toBeVisible();
      });

      await test.step("Check matches the first line to a new item, the second to that item and its pack", async () => {
        const review = new ReviewPage(page);
        const detail = review.detail();
        await review.row(new RegExp(FIRST)).click();
        await expect(detail.getByRole("heading", { name: new RegExp(FIRST) })).toBeVisible();
        // Pack questions are found by "Units per pack"; an item match never carries it (pages/review.ts).
        await expect(detail.getByLabel("Units per pack")).toHaveCount(0);
        await detail.getByRole("radio", { name: "A new item" }).check();
        await detail.getByLabel("New item name").fill("Olive oil, extra virgin");
        await detail.getByLabel("Base unit").fill("l");
        await detail.getByLabel("New pack name").fill("1 l bottle");
        await detail.getByLabel("Units in one pack").fill("1");
        await detail.getByRole("button", { name: "Create Olive oil, extra virgin and match" }).click();
        await expect(review.row(new RegExp(FIRST))).toHaveCount(0);

        // #800: a dismissed match question is asked again, so its line is never stranded unmatched.
        await review.row(new RegExp(SECOND)).click();
        await detail.getByLabel("Dismiss reason").fill("Not sure yet");
        await detail.getByRole("button", { name: /^Dismiss/ }).click();
        await expect(review.row(new RegExp(SECOND))).toHaveCount(0);
        await page.getByLabel("Status filter").selectOption("dismissed");
        await review.row(new RegExp(SECOND)).click();
        await detail.getByRole("button", { name: "Ask again" }).click();
        await expect(page).not.toHaveURL(/review_status=/);
        await expect(review.row(new RegExp(SECOND))).toBeVisible();

        await review.row(new RegExp(SECOND)).click();
        await expect(detail.getByRole("heading", { name: new RegExp(SECOND) })).toBeVisible();
        await detail.getByRole("radio", { name: "Another of your items" }).check();
        await detail.getByLabel("Which item").selectOption({ label: "Olive oil, extra virgin" });
        await expect(detail.getByLabel("Supplier's pack").locator("option:checked")).toHaveText("1 l bottle (1 l)");
        await detail.getByRole("button", { name: "Same item: Olive oil, extra virgin" }).click();
        await expect(review.row(new RegExp(SECOND))).toHaveCount(0);
        await api.runJobs();

        await page.goto("/items");
        await expect(page.getByText(/supplier lines? (is|are) not matched to an item/)).toHaveCount(0);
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
        const record = page.getByTestId("item-detail");
        await expect(record.getByRole("heading", { name: "Olive oil, extra virgin" })).toBeVisible();
        await expect(record.getByText("1 l bottle = 1 l")).toBeVisible();
        await expect(record.getByRole("row", { name: /Fresh Olive Traders/ })).toBeVisible();
        await expect(record.getByRole("row", { name: /Coast Pantry Supply/ })).toBeVisible();
        await expect(record.getByText("not compared", { exact: true })).toHaveCount(0);
      });
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });
});
