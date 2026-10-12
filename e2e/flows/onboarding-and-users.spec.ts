import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { Api, unique } from "../helpers/api";
import { deleteUser, invitationUrl, memberIdByEmail, organizationIdByName, outboxLink, testEmail } from "../helpers/auth";
import { env } from "../helpers/env";
import { watchPage } from "../helpers/guard";

// The user lifecycle with real accounts: an admin invites a buyer from the setup screen's People form, the
// invitee signs up through the real sign-up (verification and invitation links read from the auth service's
// local outbox), lands in the tenant, is promoted to admin and then removed from the same list, each with a
// confirmation, and every change leaves an audit row. Also a brand-new tenant provisioned end to end. Each test
// deletes its throwaway user through the auth service's testing route. Contract for issues 014, 021, 023, 024, 503, 655.
type Me = { tenant_id: string; role: "admin" | "buyer" };

type AuditRow = { action: string; entity_type: string; entity_id: string | null; after: { email?: string } | null };

// The API as the user signed in on this page: a JWT minted from the page's session per request, the way
// the web app's API client gets one.
function apiFor(page: Page): Api {
  return new Api(() => page.evaluate(async () => ((await (await fetch("/api/auth/token")).json()) as { token: string }).token));
}

test.describe("onboarding and users", () => {
  test("admin invites a buyer; the invitee signs up, accepts, sees the tenant, is promoted, then removed", async ({ browser, admin, adminApi }) => {
    const email = testEmail(unique("buyer"));
    const cookie = (await admin.context().cookies()).map((c) => `${c.name}=${c.value}`).join("; ");
    const context = await browser.newContext({ baseURL: env.webUrl });
    try {
      const orgId = await organizationIdByName(cookie, env.orgName);
      const tenant = (await adminApi.json<Me>("GET", "/me")).tenant_id;
      const invitationRow = admin.getByTestId(/^invitation-row-/).filter({ hasText: email });
      // Captured while the invitee is still a member (memberIdByEmail fails once they are removed); the audit
      // rows for the promotion and the removal carry this member id as their entity.
      let memberId = "";

      await test.step("admin invites a buyer from the setup screen; the pending invitation is listed", async () => {
        await admin.goto("/setup");
        const form = admin.getByRole("form", { name: "Invite member" });
        await form.getByLabel("Email").fill(email);
        await form.getByRole("button", { name: "Invite" }).click();
        await expect(invitationRow).toContainText("Invited");
        await expect(invitationRow).toContainText(/expires \w+ \d+/);
        // The mailed link points at the pending invitation the auth service holds.
        expect(await outboxLink(email, "invitation")).toBe(await invitationUrl(cookie, orgId, email));
      });

      const page = await context.newPage();
      // Deliberate: after removal the invitee's session still names the organization, so the auth service
      // refuses its full-organization read, which is what sends the app to the not-provisioned page.
      const watch = watchPage(page, [{ status: 403, path: /\/api\/auth\/organization\/get-full-organization$/ }]);
      const invitee = apiFor(page);

      await test.step("invitee signs up and verifies the email; not a member yet, so not provisioned", async () => {
        await page.goto("/sign-up");
        await page.getByLabel("Name", { exact: true }).fill("E2E Buyer");
        await page.getByLabel("Email", { exact: true }).fill(email);
        await page.getByLabel("Password", { exact: true }).fill(`Pw-${unique("x")}-9!`);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/verify/);
        // The verification link signs the invitee in (autoSignInAfterVerification) and returns through /verify, which forwards a signed-in user to the app.
        await page.goto(await outboxLink(email, "verification"));
        await expect(page.getByTestId("not-provisioned")).toBeVisible();
        await expect(page.getByTestId("pending-invitations")).toContainText(env.orgName);
      });

      await test.step("invitee accepts the mailed invitation and lands in the tenant as a buyer", async () => {
        await page.goto(await outboxLink(email, "invitation"));
        await page.getByRole("button", { name: "Accept invitation" }).click();
        await expect(page.getByTestId("app-shell")).toBeVisible();
        await expect(page.getByTestId("org-name")).toHaveText(env.orgName);
        await page.goto("/policy");
        await expect(page.getByText(/only an admin can change policy/i)).toBeVisible();
        await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
        // The API mirrors the organization role into the tenant's membership on the invitee's first call.
        expect(await invitee.json<Me>("GET", "/me")).toMatchObject({ tenant_id: tenant, role: "buyer" });
      });

      await test.step("admin promotes the buyer from the setup list in one click", async () => {
        await admin.goto("/setup");
        // The accepted invitation no longer shows as "invited" next to the member row (dogfood X1 comment).
        await expect(invitationRow).toHaveCount(0);
        memberId = await memberIdByEmail(cookie, orgId, email);
        const row = admin.getByTestId(`member-row-${memberId}`);
        await expect(row).toContainText("Buyer");
        // A role change is reversible and audited, so it needs no confirmation (#795).
        await row.getByRole("button", { name: "Make admin" }).click();
        await expect(row.getByRole("button", { name: "Make buyer" })).toBeVisible();
        await expect(row).toContainText("Admin");
        await page.reload();
        await expect(page.getByRole("button", { name: "Save", exact: true })).toBeVisible();
        await expect(page.getByText(/only an admin can change policy/i)).toHaveCount(0);
        expect(await invitee.json<Me>("GET", "/me")).toMatchObject({ tenant_id: tenant, role: "admin" });
      });

      await test.step("admin removes the member from the setup list, with a confirmation; removal ends access for unexpired tokens", async () => {
        // Captured while still a member: a token minted before the removal must stop working at once, not
        // only when it expires (#660).
        const staleToken = await page.evaluate(
          async () => ((await (await fetch("/api/auth/token")).json()) as { token: string }).token,
        );
        await admin.goto("/setup");
        const row = admin.getByTestId(`member-row-${memberId}`);
        await row.getByRole("button", { name: "Remove" }).click();
        // Nothing happens on one click: the row asks first.
        await expect(row).toContainText("Remove? They lose access now.");
        await row.getByRole("button", { name: "Remove" }).click();
        await expect(row).toHaveCount(0);
        await page.reload();
        await expect(page.getByTestId("not-provisioned")).toBeVisible();
        await invitee.expectProblem("GET", "/me", 403);
        await new Api(() => Promise.resolve(staleToken)).expectProblem("GET", "/suppliers", 403);
      });

      await test.step("every team change left an audit row", async () => {
        const memberAudit = await adminApi.json<{ items: AuditRow[] }>("GET", "/activity/audit?entity_type=member&limit=50");
        expect(memberAudit.items.some((r) => r.action === "member.update_role" && r.entity_id === memberId)).toBe(true);
        expect(memberAudit.items.some((r) => r.action === "member.remove" && r.entity_id === memberId)).toBe(true);
        const inviteAudit = await adminApi.json<{ items: AuditRow[] }>("GET", "/activity/audit?entity_type=invitation&limit=50");
        expect(inviteAudit.items.some((r) => r.action === "invitation.create" && r.after?.email === email)).toBe(true);
      });

      // The browser logs every refused resource as a console error; the response entries above already judge them.
      expect(watch.findings.filter((f) => !(f.kind === "console" && f.detail.includes("status of 403")))).toEqual([]);
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });

  test("a signed-out invitee follows the link, signs up, verifies, and lands in the inviting organization", async ({ browser, admin, adminApi }) => {
    const email = testEmail(unique("buyer"));
    const context = await browser.newContext({ baseURL: env.webUrl });
    try {
      const tenant = (await adminApi.json<Me>("GET", "/me")).tenant_id;

      await test.step("admin invites a buyer from the setup screen", async () => {
        await admin.goto("/setup");
        const form = admin.getByRole("form", { name: "Invite member" });
        await form.getByLabel("Email").fill(email);
        await form.getByRole("button", { name: "Invite" }).click();
        await expect(admin.getByTestId(/^invitation-row-/).filter({ hasText: email })).toContainText("Invited");
      });

      const page = await context.newPage();
      const watch = watchPage(page);
      const invitee = apiFor(page);

      await test.step("invitee follows the link signed out and begins sign-up", async () => {
        await page.goto(await outboxLink(email, "invitation"));
        await expect(page.getByText("Unauthorized")).toHaveCount(0);
        await page.getByRole("link", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/sign-up\?.*invitation=/);
      });

      await test.step("invitee signs up and receives verification link carrying invitation", async () => {
        await page.getByLabel("Name", { exact: true }).fill("E2E Buyer");
        await page.getByLabel("Email", { exact: true }).fill(email);
        await page.getByLabel("Password", { exact: true }).fill(`Pw-${unique("x")}-9!`);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/verify\?.*invitation=/);
      });

      await test.step("verification accepts invitation automatically and lands in organization as buyer", async () => {
        const verificationLink = await outboxLink(email, "verification");
        expect(verificationLink).toContain(encodeURIComponent("/accept-invitation"));
        await page.goto(verificationLink);
        await expect(page.getByTestId("app-shell")).toBeVisible();
        await expect(page.getByTestId("org-name")).toHaveText(env.orgName);
        await expect(page.getByTestId("not-provisioned")).toHaveCount(0);
        expect(await invitee.json<Me>("GET", "/me")).toMatchObject({ tenant_id: tenant, role: "buyer" });
      });

      expect(watch.findings).toEqual([]);
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });

  test("a brand-new tenant is provisioned end to end", async ({ browser }) => {
    const email = testEmail(unique("owner"));
    const context = await browser.newContext({ baseURL: env.webUrl });
    try {
      const page = await context.newPage();
      // The gate probes /me to learn the tenant does not exist yet; that one 403 is the signal.
      const watch = watchPage(page, [{ status: 403, path: /\/me$/ }]);

      await test.step("sign up with a fresh account", async () => {
        await page.goto("/sign-up");
        await page.getByLabel("Name", { exact: true }).fill("E2E Owner");
        await page.getByLabel("Email", { exact: true }).fill(email);
        await page.getByLabel("Password", { exact: true }).fill(`Pw-${unique("x")}-9!`);
        await page.getByRole("button", { name: "Create account" }).click();
        await expect(page).toHaveURL(/\/verify/);
        await page.goto(await outboxLink(email, "verification"));
      });

      await test.step("create an organization and provision the tenant with week-1 decisions", async () => {
        const orgName = unique("E2E Tenant");
        await page.getByRole("link", { name: "Create organization" }).click();
        await page.getByLabel(/organization name/i).fill(orgName);
        await page.getByRole("button", { name: /create/i }).click();
        await page.getByTestId("provision-tenant").waitFor();
        await page.getByLabel(/base currency/i).selectOption("EUR");
        await page.getByLabel(/region/i).selectOption("eu");
        await page.getByLabel(/keep data for/i).fill("90");
        await page.getByRole("button", { name: "Set up organization" }).click();
        await expect(page.getByTestId("app-shell")).toBeVisible();
        await expect(page.getByTestId("org-name")).toHaveText(orgName);
      });

      await test.step("visiting /provision on a provisioned tenant redirects to setup", async () => {
        await page.goto("/provision");
        await expect(page).toHaveURL(/\/setup$/);
      });

      await test.step("the new tenant is empty and isolated", async () => {
        await page.goto("/opportunities");
        await expect(page.getByText(/no opportunities match these filters/i)).toBeVisible();
        await page.goto("/suppliers");
        await expect(page.getByRole("row", { name: /Apex/ })).toHaveCount(0);
        const s = await apiFor(page).json<{ base_currency: string; region: string; retention_days: number }>("GET", "/settings");
        expect(s).toMatchObject({ base_currency: "EUR", region: "eu", retention_days: 90 });
      });

      expect(watch.findings).toEqual([]);
    } finally {
      await context.close();
      await deleteUser(email);
    }
  });
});
