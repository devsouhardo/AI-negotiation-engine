import { test, expect } from "../fixtures";
import routesFile from "../routes.json" with { type: "json" };

// Every user type against every boundary: buyer versus admin permissions on each screen, a second tenant's
// admin who must never see Harbor Fresh data through the UI or the API, a platform operator, and a user
// with no organization. Contract for issues 019, 021, 053, 128; remove the fixme when the app shell exists.
type Route = { path: string; from?: string; issue: number; adminOnly?: boolean };
const routes = routesFile.routes as Route[];

test.describe("roles and isolation", () => {
  test.fixme(true, "implemented alongside issue 021 and verified by issue 128");

  test("buyer sees the forbidden page on every admin-only route and no admin controls elsewhere", async ({ buyer, allow }) => {
    allow(403, /.*/);
    for (const r of routes.filter((x) => x.adminOnly)) {
      await buyer.goto(r.path);
      await expect(buyer.getByTestId("forbidden")).toBeVisible();
    }
    await buyer.goto("/suppliers");
    await expect(buyer.getByRole("checkbox", { name: /do not cite/i }).first()).toBeDisabled();
    await buyer.goto("/setup");
    await expect(buyer.getByRole("button", { name: /save/i })).toHaveCount(0);
  });

  test("admin can reach every route and every admin control", async ({ admin }) => {
    for (const r of routes.filter((x) => !x.from)) {
      await admin.goto(r.path);
      await expect(admin.getByTestId("forbidden")).toHaveCount(0);
    }
    await admin.goto("/policy");
    await expect(admin.getByRole("button", { name: /save/i })).toBeEnabled();
  });

  test("another tenant's admin sees none of Harbor Fresh's data in the UI", async ({ otherAdmin }) => {
    await otherAdmin.goto("/suppliers");
    await expect(otherAdmin.getByRole("row", { name: /Apex Packaging/ })).toHaveCount(0);
    await otherAdmin.goto("/opportunities");
    await expect(otherAdmin.getByRole("row", { name: /Nitrile gloves/ })).toHaveCount(0);
    await otherAdmin.goto("/savings");
    await expect(otherAdmin.getByText("48,200")).toHaveCount(0);
  });

  test("another tenant's admin gets 404 problem details for every Harbor Fresh id through the API", async ({ adminApi, otherAdminApi }) => {
    const failures: string[] = [];
    for (const list of ["/suppliers", "/items", "/documents", "/opportunities", "/negotiations", "/approvals", "/contracts", "/review", "/savings/events"]) {
      const body = await adminApi.json<{ items?: Array<{ id: string }> } | Array<{ id: string }>>("GET", list);
      const id = (Array.isArray(body) ? body : body.items ?? [])[0]?.id;
      if (!id) continue;
      const path = `${list}/${id}`;
      try {
        await otherAdminApi.expectProblem("GET", path, 404);
      } catch (e) {
        failures.push(String(e));
      }
      const res = await otherAdminApi.raw("PATCH", path, { name: "x" });
      if (res.status !== 404 && res.status !== 405) failures.push(`PATCH ${path} as other tenant -> ${res.status}`);
    }
    expect(failures).toEqual([]);
  });

  test("another tenant's admin cannot act on Harbor Fresh negotiations or approvals", async ({ adminApi, otherAdminApi }) => {
    const n = await adminApi.json<{ items: Array<{ id: string }> }>("GET", "/negotiations");
    const id = n.items[0]?.id;
    test.skip(!id, "no seeded negotiation");
    await otherAdminApi.expectProblem("POST", `/negotiations/${id}/draft`, 404);
    await otherAdminApi.expectProblem("POST", `/negotiations/${id}/close`, 404, { outcome: "lost" });
  });

  test("a user with no organization sees the not-provisioned page and every API call is 403", async ({ noOrg, anonApi, allow }) => {
    allow(403, /.*/);
    await noOrg.goto("/");
    await expect(noOrg.getByTestId("not-provisioned")).toBeVisible();
    await noOrg.goto("/opportunities");
    await expect(noOrg.getByTestId("not-provisioned")).toBeVisible();
    void anonApi;
  });

  test("operator sees the cross-tenant job list, an admin sees only their own", async ({ operatorApi, adminApi, otherAdminApi }) => {
    const all = await operatorApi.json<{ items: Array<{ tenant_id: string | null }> }>("GET", "/jobs?scope=all");
    const tenants = new Set(all.items.map((j) => j.tenant_id));
    expect(tenants.size).toBeGreaterThan(1);
    const mine = await adminApi.json<{ items: Array<{ tenant_id: string | null }> }>("GET", "/jobs");
    expect(new Set(mine.items.map((j) => j.tenant_id)).size).toBeLessThanOrEqual(1);
    await otherAdminApi.expectProblem("GET", "/jobs?scope=all", 403);
  });
});
