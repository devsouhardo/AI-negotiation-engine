import path from "node:path";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import type { Api } from "../helpers/api";
import { DocumentsPage } from "../flows/pages/documents";
import routesFile from "../routes.json" with { type: "json" };

// Route sweep (issue 293): every route in routes.json renders for buyer and admin, one test per route and role,
// with zero console errors and zero non-2xx requests (the fixture guard), exactly one main landmark, no
// not-found page, and a non-empty main. A route whose screen is not built yet (`pending`) is fixme with the
// issue that owns it. The primary navigation may only link to paths listed here.
type Route = { path: string; from?: string; upload?: string; issue: number; pending?: boolean };
const routes: Route[] = routesFile.routes;
const FIXTURES = path.resolve(import.meta.dirname, "..", "flows", "fixtures");

// `upload` routes need a record the seed does not have (a CSV to map): it is uploaded through the real screen.
async function resolve(page: Page, api: Api, r: Route): Promise<string> {
  if (r.upload) {
    const documents = new DocumentsPage(page);
    await documents.goto();
    return r.path.replace("{id}", await documents.upload(path.join(FIXTURES, r.upload)));
  }
  if (!r.from) return r.path;
  const body = await api.json<{ items?: Array<{ id: string }> } | Array<{ id: string }>>("GET", r.from);
  const id = (Array.isArray(body) ? body : body.items ?? [])[0]?.id;
  if (!id) throw new Error(`${r.path}: no seeded id from ${r.from}`);
  return r.path.replace("{id}", id);
}

// NYLAS_ENABLED is false on the local stack, so GET /mailboxes answers 404 feature_disabled by design and both
// setup screens render their "mailbox sync is off" state instead.
function allowMailboxSyncOff(r: Route, allow: (status: number, path: RegExp) => void): void {
  if (r.path === "/setup/email" || r.path === "/setup/mailboxes") allow(404, /^\/mailboxes$/);
}

// Settings are admin-read (issue 023): a buyer's setup screens get a 403 on GET /settings by design.
function allowBuyerSettings403(r: Route, allow: (status: number, path: RegExp) => void): void {
  if (r.path.startsWith("/setup")) allow(403, /^\/settings$/);
}

async function renders(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await page.waitForLoadState("networkidle");
  await expect(page.getByRole("main"), `${url} must have exactly one main landmark`).toHaveCount(1);
  const main = page.getByRole("main");
  await expect(main).toBeVisible();
  await expect(page.getByRole("heading", { name: "Page not found" }), `${url} rendered the not-found page`).toHaveCount(0);
  expect((await main.innerText()).trim().length, `${url} rendered an empty main`).toBeGreaterThan(0);
}

for (const r of routes) {
  test.describe(r.path, () => {
    test(`renders for buyer`, async ({ buyer, adminApi, allow }) => {
      test.fixme(r.pending === true, `screen not built yet (#${r.issue})`);
      allowMailboxSyncOff(r, allow);
      allowBuyerSettings403(r, allow);
      await renders(buyer, await resolve(buyer, adminApi, r));
    });

    test(`renders for admin`, async ({ admin, adminApi, allow }) => {
      test.fixme(r.pending === true, `screen not built yet (#${r.issue})`);
      allowMailboxSyncOff(r, allow);
      await renders(admin, await resolve(admin, adminApi, r));
    });
  });
}

test("every primary navigation link is a route in routes.json", async ({ admin }) => {
  await admin.goto("/approvals");
  const nav = admin.getByRole("navigation", { name: "Primary navigation" });
  await expect(nav.getByRole("link").first()).toBeVisible();
  const hrefs = await nav.getByRole("link").evaluateAll((links) => links.map((a) => a.getAttribute("href") ?? ""));
  const known = new Set(routes.map((r) => r.path.split("?")[0]));
  expect(hrefs.filter((href) => !known.has(href))).toEqual([]);
});

// Issue 599: the root not-found component renders inside the root route's shell, never a second one.
test("an unknown path renders the not-found page inside one shell", async ({ buyer }) => {
  for (const url of ["/no-such-page", "/documents/01a1114e-8fc5-7f28-a22c-d8bb10852eb6"]) {
    await buyer.goto(url);
    await buyer.waitForLoadState("networkidle");
    await expect(buyer.getByRole("heading", { name: "Page not found" })).toBeVisible();
    await expect(buyer.getByRole("navigation", { name: "Primary navigation" })).toHaveCount(1);
    await expect(buyer.getByTestId("app-sidebar")).toHaveCount(1);
    await expect(buyer.getByRole("banner")).toHaveCount(1);
    await expect(buyer.getByRole("main")).toHaveCount(1);
    await expect(buyer).toHaveTitle("Page not found · APRON");
    await expect(buyer.getByRole("link", { name: "Back to Overview" })).toHaveAttribute("href", "/");
  }
});
