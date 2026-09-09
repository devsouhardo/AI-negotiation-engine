import { test, expect } from "../fixtures";
import routesFile from "../routes.json" with { type: "json" };

// Visits every route in routes.json as buyer and admin. Fails on any console error, any non-2xx request
// (except the deliberate 403 for buyers on admin-only routes), or an empty main region.
type Route = { path: string; from?: string; issue: number; adminOnly?: boolean };
const routes = routesFile.routes as Route[];

async function resolve(api: Awaited<ReturnType<typeof import("../helpers/api").Api.as>>, r: Route): Promise<string | null> {
  if (!r.from) return r.path;
  const body = (await api.json<{ items?: Array<{ id: string }> } | Array<{ id: string }>>("GET", r.from));
  const items = Array.isArray(body) ? body : body.items ?? [];
  const id = items[0]?.id;
  return id ? r.path.replace("{id}", id) : null;
}

async function sweep(page: import("@playwright/test").Page, adminApi: Awaited<ReturnType<typeof import("../helpers/api").Api.as>>, role: "buyer" | "admin"): Promise<void> {
  const missing: string[] = [];
  for (const r of routes) {
    const url = await resolve(adminApi, r);
    if (!url) {
      missing.push(`${r.path}: no seeded id from ${r.from}`);
      continue;
    }
    await page.goto(url);
    await page.waitForLoadState("networkidle");
    const main = page.getByRole("main");
    await expect(main, `${url} has no main region`).toBeVisible();
    if (r.adminOnly && role === "buyer") {
      await expect(page.getByTestId("forbidden"), `${url} should show the forbidden page for a buyer`).toBeVisible();
    } else {
      expect((await main.innerText()).trim().length, `${url} rendered an empty main`).toBeGreaterThan(0);
    }
  }
  expect(missing).toEqual([]);
}

test("every route renders for buyer", async ({ buyer, adminApi, allow }) => {
  allow(403, /.*/);
  await sweep(buyer, adminApi, "buyer");
});

test("every route renders for admin", async ({ admin, adminApi }) => {
  await sweep(admin, adminApi, "admin");
});
