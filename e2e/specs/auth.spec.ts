import { test as base, expect } from "@playwright/test";
import { account, env } from "../helpers/env";
import { paceSignIn, signIn, submitSignIn } from "../helpers/session";
import { watchPage } from "../helpers/guard";
import { Api } from "../helpers/api";
import { fetchRouteParamIds } from "../route-params";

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
    await paceSignIn();
    await page.getByRole("button", { name: /continue|sign in/i }).click();
    await expect(page.getByText(/incorrect|invalid/i)).toBeVisible();
    expect(watch.findings.filter((f) => f.detail.includes("-> 5"))).toEqual([]);
    await context.close();
  });

  base("a signed-out visitor is redirected from every app route", async ({ browser }) => {
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    for (const route of ["/opportunities", "/policy", "/setup"]) {
      await page.goto(route);
      await page.waitForURL(/sign-in/);
    }
    await context.close();
  });

  base("the home page stays public: it says what APRON is and links the privacy policy", async ({ browser }) => {
    // `/` is the homepage registered on the Google OAuth consent screen (apps/web/src/routes/index.tsx),
    // so it must render signed out instead of redirecting.
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { name: /procurement negotiation/i })).toBeVisible();
    await expect(page.getByRole("link", { name: /privacy policy/i })).toHaveAttribute("href", "/privacy");
    await expect(page.locator("body")).toHaveCSS("background-color", "rgb(0, 0, 0)");
    expect(page.url()).not.toMatch(/sign-in/);
    expect(watch.findings).toEqual([]);
    await context.close();
  });

  base("a deep link survives sign-in: signed out, sign in, land on the deep link", async ({ browser }) => {
    const api = await Api.as("buyer");
    const { negotiationId } = await fetchRouteParamIds(api);
    const deepLink = `/negotiations/${negotiationId}`;
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page, [{ status: 401, path: /\/me$/ }]);

    await page.goto(deepLink);
    await page.waitForURL(/\/sign-in\?next=/);
    expect(new URL(page.url()).searchParams.get("next")).toBe(deepLink);

    await submitSignIn(page, account("buyer").email, account("buyer").password, account("buyer").org);
    await page.waitForURL((u) => u.pathname + u.search === deepLink);
    await expect(page.getByTestId("app-shell")).toBeVisible();
    expect(watch.findings).toEqual([]);
    await context.close();
  });

  base("a signed-out visit issues no tenant API request", async ({ browser }) => {
    const context = await browser.newContext({ baseURL: env.webUrl });
    const page = await context.newPage();
    const watch = watchPage(page);
    const requestedUrls: string[] = [];
    page.on("request", (req) => {
      requestedUrls.push(req.url());
    });

    await page.goto("/policy");
    await page.waitForURL(/sign-in/);
    await expect(page.getByRole("heading", { name: /sign in/i })).toBeVisible();
    await page.waitForLoadState("networkidle");

    const apiRequests = requestedUrls.filter((url) => url.startsWith(env.apiUrl));
    expect(apiRequests).toEqual([]);

    const forbiddenAuthRequests = requestedUrls.filter((url) =>
      /\/api\/auth\/(token|organization\/|sign-out)/.test(url),
    );
    expect(forbiddenAuthRequests).toEqual([]);
    expect(watch.findings).toEqual([]);
    await context.close();
  });
});
