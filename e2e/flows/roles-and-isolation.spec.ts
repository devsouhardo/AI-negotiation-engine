import type { Page as PlaywrightPage } from "@playwright/test";
import { test, expect } from "../fixtures";
import { Api, unique } from "../helpers/api";
import { deleteUser, outboxLink, testEmail } from "../helpers/auth";
import { env } from "../helpers/env";
import { watchPage } from "../helpers/guard";
import routesFile from "../routes.json" with { type: "json" };

// Every user type against every boundary: buyer versus admin permissions on each screen, a second tenant's
// admin (Nordic Test Co, provisioned empty) who must never see Harbor Fresh data through the UI or the API,
// a platform operator, a user with no organization, and an owner of two orgs who switches between them.
// Contract for issues 019, 021, 053, 128, 661.

// `pending` routes belong to screens not built yet; specs/routes.spec.ts reports them as fixme.
type Route = { path: string; from?: string; issue: number; pending?: boolean };
const routes: Route[] = routesFile.routes;

type Page<T> = { items: T[] };
type Row = { id: string };
type Me = { tenant_id: string; role: string; is_operator: boolean };
type Job = { id: string; tenant_id: string | null; name: string };
type Supplier = { id: string; name: string; do_not_cite: boolean };
type Negotiation = { id: string; state: string; round: number };
type Approval = { id: string; status: string };

function apiFor(page: PlaywrightPage): Api {
  return new Api(() =>
    page.evaluate(async () =>
      ((await (await fetch("/api/auth/token")).json()) as { token: string }).token,
    ),
  );
}

test.describe("roles and isolation", () => {
  test("buyer sees admin screens read-only and no admin controls elsewhere", async ({ buyer, buyerApi, allow }) => {
    // No route shows a forbidden page: policy (issue 263) renders read-only for a buyer, setup says
    // "Admin only" (settings are admin-read, issue 023), and the API refuses the buyer's writes.
    await buyer.goto("/policy");
    await expect(buyer.getByText(/only an admin can change policy/i)).toBeVisible();
    await expect(buyer.getByRole("button", { name: /save/i })).toHaveCount(0);
    await expect(buyer.getByLabel(/max price concession ask/i)).toBeDisabled();
    await expect(buyer.getByRole("switch", { name: /low risk approved by policy/i })).toBeDisabled();
    await expect(buyer.getByRole("button", { name: /^Level 2:/ })).toBeDisabled();
    const policy = await buyerApi.expectProblem("PUT", "/policy", 403, { max_concession_pct: "5" });
    expect(policy.type).toBe("forbidden");

    // Do-not-cite is an admin control: the switch is there but locked, and the API refuses the buyer.
    const suppliers = await buyerApi.json<Page<Supplier>>("GET", "/suppliers");
    const apex = suppliers.items.find((s) => s.name.startsWith("Apex"));
    if (!apex) throw new Error("seeded Apex Packaging supplier not found");
    await buyer.goto(`/suppliers/${apex.id}`);
    await expect(buyer.getByRole("switch", { name: `Do not cite ${apex.name}` })).toBeDisabled();
    await expect(buyer.getByText(/Only an admin can change this\./)).toBeVisible();
    const dnc = await buyerApi.expectProblem("PATCH", `/suppliers/${apex.id}`, 403, { do_not_cite: !apex.do_not_cite });
    expect(dnc.type).toBe("forbidden");
    expect((await buyerApi.json<Supplier>("GET", `/suppliers/${apex.id}`)).do_not_cite).toBe(apex.do_not_cite);

    // The digest test send is an admin action with no buyer button.
    await buyer.goto("/digest");
    await expect(buyer.getByRole("main")).toContainText(/digest/i);
    await expect(buyer.getByRole("button", { name: /send test/i })).toHaveCount(0);

    // Tenant settings: buyers may neither read nor write them (issue 023, test_buyer_get_403), so the
    // screen's GET /settings is a deliberate 403 and it renders "Admin only" (issue 024) with no form.
    allow(403, /^\/settings$/);
    await buyer.goto("/setup");
    await expect(buyer.getByText("Admin only", { exact: true })).toBeVisible();
    await expect(buyer.getByRole("button", { name: /save/i })).toHaveCount(0);
    await expect(buyer.getByLabel(/base currency/i)).toHaveCount(0);
    expect((await buyerApi.expectProblem("GET", "/settings", 403)).type).toBe("forbidden");
  });

  test("admin can reach every route and every admin control", async ({ admin, adminApi, allow }) => {
    expect((await adminApi.json<Me>("GET", "/me")).role).toBe("admin");
    // Mailbox sync (Nylas) is off on the local stack: the setup screens' GET /mailboxes answers 404
    // feature_disabled on purpose and the page renders that state.
    allow(404, /\/mailboxes$/);
    // Static routes only: detail routes are swept per record by specs/routes.spec.ts.
    for (const r of routes.filter((x) => !x.pending && !x.path.includes("{id}"))) {
      await admin.goto(r.path);
      await admin.waitForLoadState("networkidle");
      await expect(admin.getByRole("heading", { name: "Page not found" }), r.path).toHaveCount(0);
      await expect(admin.getByText(/^read.only/i), `${r.path} is read-only for an admin`).toHaveCount(0);
    }

    // Policy: every control enabled, and an edit arms Save (not clicked: the policy spec owns saving).
    await admin.goto("/policy");
    await expect(admin.getByLabel(/max price concession ask/i)).toBeEnabled();
    const lowRisk = admin.getByRole("switch", { name: /low risk approved by policy/i });
    await expect(lowRisk).toBeEnabled();
    const save = admin.getByRole("button", { name: /save/i });
    await expect(save).toBeDisabled();
    await lowRisk.click();
    await expect(save).toBeEnabled();

    const apex = (await adminApi.json<Page<Supplier>>("GET", "/suppliers")).items.find((s) => s.name.startsWith("Apex"));
    if (!apex) throw new Error("seeded Apex Packaging supplier not found");
    await admin.goto(`/suppliers/${apex.id}`);
    await expect(admin.getByRole("switch", { name: `Do not cite ${apex.name}` })).toBeEnabled();

    await admin.goto("/setup");
    await expect(admin.getByLabel(/base currency/i)).toBeEnabled();
    await expect(admin.getByRole("button", { name: /save/i })).toBeVisible();

    await admin.goto("/digest");
    await expect(admin.getByRole("button", { name: /send test/i })).toBeVisible();
  });

  test("another tenant's admin sees none of Harbor Fresh's data in the UI", async ({ otherAdmin, adminApi, allow }) => {
    // The negatives below mean something only because Harbor Fresh has these rows.
    const harbor = await adminApi.json<Page<Supplier>>("GET", "/suppliers");
    const apex = harbor.items.find((s) => s.name.startsWith("Apex Packaging"));
    if (!apex) throw new Error("seeded Apex Packaging supplier not found");

    await otherAdmin.goto("/suppliers");
    await expect(otherAdmin.getByTestId("org-name")).toHaveText("Nordic Test Co");
    await expect(otherAdmin.getByText("No suppliers yet.")).toBeVisible();
    await expect(otherAdmin.getByRole("row", { name: /Apex Packaging/ })).toHaveCount(0);

    await otherAdmin.goto("/opportunities");
    await expect(otherAdmin.getByText("No opportunities match these filters.")).toBeVisible();
    await expect(otherAdmin.getByRole("row", { name: /Nitrile gloves/ })).toHaveCount(0);

    await otherAdmin.goto("/negotiations");
    await expect(otherAdmin.getByText("No negotiations yet.")).toBeVisible();

    await otherAdmin.goto("/savings");
    await expect(otherAdmin.getByText("No savings yet.")).toBeVisible();
    await expect(otherAdmin.getByText("48,200")).toHaveCount(0);

    // A Harbor Fresh id typed into the URL resolves to nothing for Nordic: the API answers 404 by design.
    allow(404, new RegExp(`^/suppliers/${apex.id}(/profile)?$`));
    await otherAdmin.goto(`/suppliers/${apex.id}`);
    await expect(otherAdmin.getByText("This supplier is not in your workspace.")).toBeVisible();
    await expect(otherAdmin.getByText(/Apex/)).toHaveCount(0);
  });

  test("another tenant's admin gets 404 problem details for every Harbor Fresh id through the API", async ({ adminApi, otherAdminApi }) => {
    const failures: string[] = [];
    for (const list of ["/suppliers", "/items", "/documents", "/opportunities", "/negotiations", "/approvals", "/contracts", "/quotes", "/rfqs", "/review"]) {
      const body = await adminApi.json<Page<Row> | Row[]>("GET", list);
      const id = (Array.isArray(body) ? body : body.items)[0]?.id;
      if (!id) {
        failures.push(`${list}: no seeded row to probe`);
        continue;
      }
      // Harbor Fresh reads its own row; Nordic gets not_found, never forbidden, so existence does not leak.
      await adminApi.json("GET", `${list}/${id}`);
      const problem = await otherAdminApi.expectProblem("GET", `${list}/${id}`, 404).catch((e: unknown) => String(e));
      if (typeof problem === "string") failures.push(problem);
      else if (problem.type !== "not_found") failures.push(`${list}/${id} problem type ${problem.type}`);
    }
    // Savings events have no detail route: Nordic's list must not carry any Harbor Fresh event.
    const harborEvents = await adminApi.json<Row[]>("GET", "/savings/events");
    expect(harborEvents.length).toBeGreaterThan(0);
    expect(await otherAdminApi.json<Row[]>("GET", "/savings/events")).toEqual([]);
    expect(failures).toEqual([]);
  });

  test("another tenant's admin cannot act on Harbor Fresh negotiations or approvals", async ({ adminApi, otherAdminApi }) => {
    const negotiation = (await adminApi.json<Page<Negotiation>>("GET", "/negotiations")).items[0];
    const approval = (await adminApi.json<Approval[]>("GET", "/approvals")).find((a) => a.status === "pending");
    const opportunity = (await adminApi.json<Page<Row>>("GET", "/opportunities?status=open")).items[0];
    if (!negotiation || !approval || !opportunity) throw new Error("seed has no negotiation, pending approval or open opportunity");

    const n = `/negotiations/${negotiation.id}`;
    const writes: Array<[string, string, unknown?]> = [
      ["POST", `/opportunities/${opportunity.id}/negotiate`],
      ["POST", `${n}/target`, { target_price: "1.00", walk_away_price: "1.10" }],
      ["POST", `${n}/draft`],
      ["PUT", `${n}/draft`, { body: "cross-tenant edit" }],
      ["POST", `${n}/draft/recheck`],
      ["POST", `${n}/reassess`],
      ["POST", `${n}/accept-counter`],
      ["POST", `${n}/reclassify`, { kind: "accept" }],
      ["POST", `${n}/submit`],
      ["POST", `${n}/send`],
      ["POST", `${n}/mark-sent`, {}],
      ["POST", `${n}/close`, { outcome: "lost" }],
      ["POST", `/approvals/${approval.id}/approve`, {}],
      ["POST", `/approvals/${approval.id}/reject`, { reason: "cross-tenant" }],
    ];
    const failures: string[] = [];
    for (const [method, path, body] of writes) {
      const problem = await otherAdminApi.expectProblem(method, path, 404, body).catch((e: unknown) => String(e));
      if (typeof problem === "string") failures.push(problem);
      else if (problem.type !== "not_found") failures.push(`${method} ${path} problem type ${problem.type}`);
    }
    expect(failures).toEqual([]);

    // Nothing moved on the Harbor Fresh side.
    const after = await adminApi.json<Negotiation>("GET", n);
    expect({ state: after.state, round: after.round }).toEqual({ state: negotiation.state, round: negotiation.round });
    expect((await adminApi.json<Approval>("GET", `/approvals/${approval.id}`)).status).toBe("pending");
  });

  test("a user with no organization sees the not-provisioned page and every API call is 403", async ({ noOrg }) => {
    await noOrg.goto("/");
    await expect(noOrg.getByTestId("not-provisioned")).toBeVisible();
    await expect(noOrg.getByTestId("app-shell")).toHaveCount(0);
    await noOrg.goto("/opportunities");
    await expect(noOrg.getByTestId("not-provisioned")).toBeVisible();
    await expect(noOrg.getByRole("row")).toHaveCount(0);

    // A signed-in token without an organization resolves no tenant: 403 no_organization everywhere.
    const noOrgApi = await Api.as("noOrg");
    const failures: string[] = [];
    for (const path of ["/me", "/suppliers", "/items", "/documents", "/opportunities", "/negotiations", "/approvals", "/contracts", "/quotes", "/rfqs", "/review", "/savings/events", "/policy", "/settings", "/jobs"]) {
      const problem = await noOrgApi.expectProblem("GET", path, 403).catch((e: unknown) => String(e));
      if (typeof problem === "string") failures.push(problem);
      else if (problem.type !== "no_organization") failures.push(`${path} problem type ${problem.type}`);
    }
    const write = await noOrgApi.expectProblem("POST", "/suppliers", 403, { name: "No Org Supplier" }).catch((e: unknown) => String(e));
    if (typeof write === "string") failures.push(write);
    expect(failures).toEqual([]);
  });

  test("operator sees the cross-tenant job list, an admin sees only their own", async ({ operatorApi, adminApi, otherAdminApi }) => {
    const harbor = (await adminApi.json<Me>("GET", "/me")).tenant_id;
    const nordic = (await otherAdminApi.json<Me>("GET", "/me")).tenant_id;
    expect((await operatorApi.json<Me>("GET", "/me")).is_operator).toBe(true);

    // One real job per tenant: a tenant export is the admin action that enqueues one without touching data.
    const harborJob = (await adminApi.json<{ job_id: string }>("POST", "/tenant/export")).job_id;
    const nordicJob = (await otherAdminApi.json<{ job_id: string }>("POST", "/tenant/export")).job_id;

    // The operator reads any tenant's jobs by naming it, including a single job by id.
    const nordicJobs = await operatorApi.json<Job[]>("GET", `/jobs?tenant_id=${nordic}`);
    expect(nordicJobs.map((j) => j.id)).toContain(nordicJob);
    expect(new Set(nordicJobs.map((j) => j.tenant_id))).toEqual(new Set([nordic]));
    expect((await operatorApi.json<Job[]>("GET", "/jobs")).map((j) => j.id)).toContain(harborJob);
    expect((await operatorApi.json<Job>("GET", `/jobs/${nordicJob}`)).tenant_id).toBe(nordic);

    // An admin sees only their own tenant's jobs and is refused another tenant's list or job.
    const mine = await adminApi.json<Job[]>("GET", "/jobs");
    expect(mine.map((j) => j.id)).toContain(harborJob);
    expect(new Set(mine.map((j) => j.tenant_id))).toEqual(new Set([harbor]));
    expect((await adminApi.expectProblem("GET", `/jobs?tenant_id=${nordic}`, 403)).type).toBe("forbidden");
    expect((await adminApi.expectProblem("GET", `/jobs/${nordicJob}`, 404)).type).toBe("not_found");
    expect((await otherAdminApi.expectProblem("GET", `/jobs?tenant_id=${harbor}`, 403)).type).toBe("forbidden");
  });

  test("owner of two orgs switches and sees only the active org's suppliers", async ({ browser }) => {
    const email = testEmail(unique("owner2"));
    const context = await browser.newContext({ baseURL: env.webUrl });
    try {
      const page = await context.newPage();
      const watch = watchPage(page, [{ status: 403, path: /\/me$/ }]); // the tenant gate probes /me while each new org is unprovisioned

      await test.step("sign up with a fresh account", async () => {
        await page.goto("/sign-up");
        await page.getByLabel("Name", { exact: true }).fill("E2E Two Org Owner");
        await page.getByLabel("Email", { exact: true }).fill(email);
        await page.getByLabel("Password", { exact: true }).fill(`Pw-${unique("x")}-9!`);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/verify/);
        await page.goto(await outboxLink(email, "verification"));
      });

      const orgNameA = unique("E2E Org A");
      await test.step("create and provision org A", async () => {
        await page.getByRole("link", { name: "Create organization" }).click();
        await page.getByLabel(/organization name/i).fill(orgNameA);
        await page.getByRole("button", { name: /create/i }).click();
        await page.getByTestId("provision-tenant").waitFor();
        await page.getByLabel(/base currency/i).selectOption("EUR");
        await page.getByLabel(/region/i).selectOption("eu");
        await page.getByLabel(/keep data for/i).fill("90");
        await page.getByRole("button", { name: "Set up organization" }).click();
        await expect(page.getByTestId("app-shell")).toBeVisible();
        await expect(page.getByTestId("org-name")).toHaveText(orgNameA);
      });

      const supplierA = unique("Switch Supplier");
      const tenantA = (await apiFor(page).json<Me>("GET", "/me")).tenant_id;
      await apiFor(page).json("POST", "/suppliers", { name: supplierA });

      const orgNameB = unique("E2E Org B");
      await test.step("create and provision org B", async () => {
        await page.goto("/create-organization");
        await page.getByLabel(/organization name/i).fill(orgNameB);
        await page.getByRole("button", { name: /create/i }).click();
        await page.getByTestId("provision-tenant").waitFor();
        await page.getByLabel(/base currency/i).selectOption("EUR");
        await page.getByLabel(/region/i).selectOption("eu");
        await page.getByLabel(/keep data for/i).fill("90");
        await page.getByRole("button", { name: "Set up organization" }).click();
        await expect(page.getByTestId("app-shell")).toBeVisible();
        await expect(page.getByTestId("org-name")).toHaveText(orgNameB);
      });

      await test.step("org B has no suppliers", async () => {
        await page.goto("/suppliers");
        await expect(page.getByText(/no suppliers yet/i)).toBeVisible();
        await expect(page.getByRole("row", { name: supplierA })).toHaveCount(0);
      });

      await test.step("switch to org A lands on overview and shows supplier", async () => {
        await page.getByTestId("org-name").click();
        await page.getByRole("button", { name: new RegExp(`^${orgNameA}`) }).click();
        await expect(page.getByTestId("org-name")).toHaveText(orgNameA);
        await expect(page).toHaveURL(/\/$/);
        await page.goto("/suppliers");
        await expect(page.getByRole("row", { name: supplierA })).toBeVisible();
      });

      await test.step("switch to B without reload resets cache and lands on overview", async () => {
        await page.getByTestId("org-name").click();
        await page.getByRole("button", { name: new RegExp(`^${orgNameB}`) }).click();
        await expect(page.getByTestId("org-name")).toHaveText(orgNameB);
        await expect(page).toHaveURL(/\/$/);
        await expect(page.getByText(supplierA)).toHaveCount(0);
        const tenantB = (await apiFor(page).json<Me>("GET", "/me")).tenant_id;
        expect(tenantB).not.toBe(tenantA);

        await page.getByTestId("org-name").click();
        await expect(page.getByRole("button", { name: new RegExp(`^${orgNameB}\\s*Active$`) })).toHaveAttribute("aria-current", "true");
        await page.getByTestId("org-name").click();
      });

      await test.step("switch back to A shows supplier without stale delay", async () => {
        await page.getByTestId("org-name").click();
        await page.getByRole("button", { name: new RegExp(`^${orgNameA}`) }).click();
        await expect(page.getByTestId("org-name")).toHaveText(orgNameA);
        await expect(page).toHaveURL(/\/$/);
        await page.goto("/suppliers");
        await expect(page.getByRole("row", { name: supplierA })).toBeVisible();
      });

      expect(watch.findings).toEqual([]);
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });
});
