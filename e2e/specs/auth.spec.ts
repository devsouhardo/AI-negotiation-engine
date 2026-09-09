import { test as base, expect } from "@playwright/test";
import { account, env } from "../helpers/env";
import { signIn } from "../helpers/session";
import { watchPage } from "../helpers/guard";

// The one spec that pays the login tax on purpose: it proves the real Better Auth sign-in, org selection and
// sign-out work. Every other spec loads the saved session state instead.
base.describe("authentication", () => {
  base("buyer signs in through the sign-in screen, lands in the app shell, signs out", async ({ browser }) => {
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page, [{ status: 401, path: /\/me$/ }]); // the first /me before the session exists
    await signIn(page, "buyer");
    await expect(page.getByTestId("app-shell")).toBeVisible();
    await expect(page.getByTestId("org-name")).toHaveText(env.orgName);
    await page.getByTestId("user-menu").click();
    await page.getByRole("menuitem", { name: /sign out/i }).click();
    await page.waitForURL(/sign-in/);
    expect(watch.findings).toEqual([]);
    await context.close();
  });

  base("wrong password is rejected without a server error", async ({ browser }) => {
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page, [{ status: 401, path: /\/api\/auth\/sign-in/ }]);
    await page.goto("/sign-in");
    await page.getByLabel(/email|identifier/i).fill(account("buyer").email);
    await page.getByRole("button", { name: /continue/i }).click();
    await page.getByLabel(/password/i).fill("not-the-password");
    await page.getByRole("button", { name: /continue|sign in/i }).click();
    await expect(page.getByText(/incorrect|invalid/i)).toBeVisible();
    expect(watch.findings.filter((f) => f.detail.includes("-> 5"))).toEqual([]);
    await context.close();
  });

  base("a signed-out visitor is redirected from every app route", async ({ browser }) => {
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    for (const route of ["/", "/opportunities", "/policy"]) {
      await page.goto(route);
      await page.waitForURL(/sign-in/);
    }
    await context.close();
  });
});
