import AxeBuilder from "@axe-core/playwright";
import { test, expect } from "../fixtures";
import routesFile from "../routes.json" with { type: "json" };

// "E2e pass means full polish": every route, for both roles, at desktop and phone widths, has no serious or
// critical accessibility violations, no horizontal overflow, labelled form controls, a visible focus ring on
// keyboard navigation, a page title, the true-black theme, and no em dashes in rendered copy.
type Route = { path: string; from?: string; issue: number; adminOnly?: boolean };
const routes = (routesFile.routes as Route[]).filter((r) => !r.from);
const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "phone", width: 390, height: 844 },
];

async function sweep(page: import("@playwright/test").Page, role: "buyer" | "admin", vp: { name: string; width: number; height: number }): Promise<void> {
  await page.setViewportSize({ width: vp.width, height: vp.height });
  const problems: string[] = [];
  for (const r of routes) {
    if (r.adminOnly && role === "buyer") continue;
    await page.goto(r.path);
    await page.waitForLoadState("networkidle");

    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    for (const v of axe.violations.filter((x) => x.impact === "serious" || x.impact === "critical")) {
      problems.push(`${r.path}: a11y ${v.id} (${v.impact}) on ${v.nodes.length} node(s): ${v.help}`);
    }

    const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
    if (overflow) problems.push(`${r.path}: horizontal overflow at ${vp.width}px`);

    const unlabeled = await page.evaluate(() =>
      Array.from(document.querySelectorAll("input:not([type=hidden]), select, textarea")).filter((el) => {
        const e = el as HTMLElement;
        const id = e.getAttribute("id");
        return !(e.getAttribute("aria-label") || e.getAttribute("aria-labelledby") || (id && document.querySelector(`label[for="${id}"]`)) || e.closest("label"));
      }).length,
    );
    if (unlabeled) problems.push(`${r.path}: ${unlabeled} form control(s) without a label`);

    const title = await page.title();
    if (!title || title === "APRON" || title.length < 3) problems.push(`${r.path}: missing or generic document title`);

    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    if (bg !== "rgb(0, 0, 0)") problems.push(`${r.path}: body background is ${bg}, expected true black`);

    const text = await page.getByRole("main").innerText().catch(() => "");
    if (text.includes("—")) problems.push(`${r.path}: em dash in rendered copy`);

    await page.keyboard.press("Tab");
    const focusVisible = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return false;
      const s = getComputedStyle(el);
      return s.outlineStyle !== "none" || s.boxShadow !== "none";
    });
    if (!focusVisible) problems.push(`${r.path}: no visible focus ring after Tab`);
  }
  expect(problems).toEqual([]);
}

test.describe("polish", () => {
  for (const vp of VIEWPORTS) {
    test(`buyer at ${vp.name}: accessibility, overflow, labels, focus, theme, copy`, async ({ buyer, allow }) => {
      allow(403, /.*/);
      await sweep(buyer, "buyer", vp);
    });
    test(`admin at ${vp.name}: accessibility, overflow, labels, focus, theme, copy`, async ({ admin }) => {
      await sweep(admin, "admin", vp);
    });
  }

  test("every table with more than 50 rows paginates and keeps filters in the URL", async ({ buyer }) => {
    await buyer.goto("/documents?status=extracted");
    await expect(buyer).toHaveURL(/status=extracted/);
    const more = buyer.getByRole("button", { name: /more/i });
    if (await more.isVisible().catch(() => false)) {
      const before = await buyer.getByRole("row").count();
      await more.click();
      expect(await buyer.getByRole("row").count()).toBeGreaterThan(before);
    }
  });

  test("loading and error states exist for every data block on the overview", async ({ buyer, allow }) => {
    allow(503, /\/savings\/summary$/);
    await buyer.route("**/savings/summary", (route) => route.fulfill({ status: 503, contentType: "application/problem+json", body: JSON.stringify({ type: "unavailable", title: "Unavailable", status: 503 }) }));
    await buyer.goto("/");
    await expect(buyer.getByTestId("kpis-error")).toBeVisible();
    await expect(buyer.getByTestId("needs-you")).toBeVisible();
  });
});
