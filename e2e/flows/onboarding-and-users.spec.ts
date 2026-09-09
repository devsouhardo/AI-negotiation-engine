import { test as base, expect } from "@playwright/test";
import { test } from "../fixtures";
import { Api, unique } from "../helpers/api";
import { deleteUser, inviteToOrganization, organizationIdByName, removeFromOrganization, setOrganizationRole, TEST_OTP, testEmail, userIdByEmail } from "../helpers/clerk";
import { env } from "../helpers/env";
import { signInWith } from "../helpers/session";
import { watchPage } from "../helpers/guard";

// The user lifecycle with real accounts: an admin invites a buyer, the invitee signs up through Clerk's real
// sign-up (dev-instance test code), lands in the tenant, is promoted to admin, then removed. Also a brand-new
// tenant provisioned end to end. Creates throwaway users and deletes them at the end. Contract for issues
// 014, 021, 023, 024; remove the fixme when the setup screen and app shell exist.
test.describe("onboarding and users", () => {
  test.fixme(true, "implemented alongside issues 021, 023 and 024");
  const created: string[] = [];

  base.afterAll(async () => {
    for (const email of created) {
      try {
        await deleteUser(await userIdByEmail(email));
      } catch {
        /* already gone */
      }
    }
  });

  test("admin invites a buyer; the invitee signs up, accepts, sees the tenant, is promoted, then removed", async ({ browser, admin, adminApi }) => {
    const email = testEmail(unique("buyer"));
    created.push(email);
    const orgId = await organizationIdByName(env.orgName);
    const inviterId = await userIdByEmail(env.accounts.admin!.email);

    await test.step("admin sends the invitation from the setup screen", async () => {
      await admin.goto("/setup");
      await admin.getByLabel(/invite email/i).fill(email);
      await admin.getByLabel(/role/i).selectOption("buyer");
      await admin.getByRole("button", { name: /invite/i }).click();
      await expect(admin.getByRole("row", { name: email })).toContainText(/pending/i);
    });

    // The screen sends the invitation through the API; the suite reads the accept URL from Clerk's backend
    // because there is no inbox to open. The invitee still walks the real sign-up.
    const { url } = await inviteToOrganization(orgId, email, "org:member", inviterId);

    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page, [{ status: 401, path: /\/me$/ }]);
    await test.step("invitee opens the link, completes sign-up with the dev-instance code, lands in the app", async () => {
      await page.goto(url);
      await page.getByLabel(/password/i).fill(`Pw-${unique("x")}-9!`);
      await page.getByRole("button", { name: /continue|sign up/i }).click();
      const code = page.getByLabel(/code/i);
      if (await code.isVisible({ timeout: 5_000 }).catch(() => false)) {
        await code.fill(TEST_OTP);
        await page.getByRole("button", { name: /continue|verify/i }).click();
      }
      await expect(page.getByTestId("app-shell")).toBeVisible();
      await expect(page.getByTestId("org-name")).toHaveText(env.orgName);
      await page.goto("/policy");
      await expect(page.getByTestId("forbidden")).toBeVisible();
    });

    await test.step("membership row mirrors the Clerk role as buyer", async () => {
      const members = await adminApi.json<{ items: Array<{ email: string; role: string }> }>("GET", "/members");
      expect(members.items.find((m) => m.email === email)?.role).toBe("buyer");
    });

    await test.step("promotion to admin unlocks the policy screen after the next request", async () => {
      await setOrganizationRole(orgId, await userIdByEmail(email), "org:admin");
      await page.reload();
      await page.goto("/policy");
      await expect(page.getByRole("button", { name: /save/i })).toBeEnabled();
    });

    await test.step("removal ends access", async () => {
      await removeFromOrganization(orgId, await userIdByEmail(email));
      await page.reload();
      await expect(page.getByTestId("not-provisioned")).toBeVisible();
    });

    expect(watch.findings.filter((f) => f.detail.includes("-> 5"))).toEqual([]);
    await context.close();
  });

  test("a brand-new tenant is provisioned end to end", async ({ browser }) => {
    const email = testEmail(unique("owner"));
    created.push(email);
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page, [{ status: 401, path: /\/me$/ }, { status: 403, path: /\/me$/ }]);

    await test.step("sign up with a fresh account", async () => {
      await page.goto("/sign-up");
      await page.getByLabel(/email/i).fill(email);
      await page.getByLabel(/password/i).fill(`Pw-${unique("x")}-9!`);
      await page.getByRole("button", { name: /continue|sign up/i }).click();
      await page.getByLabel(/code/i).fill(TEST_OTP);
      await page.getByRole("button", { name: /continue|verify/i }).click();
    });

    await test.step("create an organization and provision the tenant with week-1 decisions", async () => {
      const orgName = unique("E2E Tenant");
      await page.getByLabel(/organization name/i).fill(orgName);
      await page.getByRole("button", { name: /create/i }).click();
      await page.getByTestId("provision-tenant").waitFor();
      await page.getByLabel(/base currency/i).selectOption("EUR");
      await page.getByLabel(/region/i).selectOption("eu");
      await page.getByLabel(/retention/i).fill("90");
      await page.getByRole("button", { name: /provision/i }).click();
      await expect(page.getByTestId("app-shell")).toBeVisible();
      await expect(page.getByTestId("org-name")).toHaveText(orgName);
    });

    await test.step("the new tenant is empty and isolated", async () => {
      await page.goto("/opportunities");
      await expect(page.getByText(/no opportunities yet/i)).toBeVisible();
      await page.goto("/suppliers");
      await expect(page.getByRole("row", { name: /Apex/ })).toHaveCount(0);
      const token = await page.evaluate(async () => (window as unknown as { Clerk: { session: { getToken: () => Promise<string> } } }).Clerk.session.getToken());
      const api = new Api(token);
      const s = await api.json<{ base_currency: string; region: string; retention_days: number }>("GET", "/settings");
      expect(s).toMatchObject({ base_currency: "EUR", region: "eu", retention_days: 90 });
    });

    expect(watch.findings.filter((f) => f.detail.includes("-> 5"))).toEqual([]);
    await context.close();
  });
});
