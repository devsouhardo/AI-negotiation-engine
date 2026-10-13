import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { DocumentsPage } from "../flows/pages/documents";
import routesFile from "../routes.json" with { type: "json" };

// "E2e pass means full polish": every route, for both roles, at desktop and phone widths, has no serious or
// critical accessibility violations, no horizontal overflow, labelled form controls, a visible focus ring on
// keyboard navigation, a page title, the true-black theme, no em dashes in rendered copy, and no raw six-place Decimal. Routes whose
// screen is not built yet (`pending`) are fixme in specs/routes.spec.ts and skipped here.
// `upload` routes (#613: the document map screen) get their id from a fixture uploaded through the real screen.
type Route = { path: string; from?: string; upload?: string; issue: number; pending?: boolean };
const routes = (routesFile.routes as Route[]).filter((r) => (!r.path.includes("{id}") || r.upload) && !r.pending);
const FIXTURES = path.resolve(import.meta.dirname, "..", "flows", "fixtures");
const VIEWPORTS = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "phone", width: 390, height: 844 },
];


type ContrastData ={ fgColor: string; bgColor: string; contrastRatio: number };

async function sweep(page: Page, vp: { width: number; height: number }): Promise<void> {
  await page.setViewportSize({ width: vp.width, height: vp.height });
  const problems: string[] = [];
  for (const r of routes) {
    if (r.upload) {
      const documents = new DocumentsPage(page);
      await documents.goto();
      await page.goto(r.path.replace("{id}", await documents.upload(path.join(FIXTURES, r.upload))));
    } else {
      await page.goto(r.path);
    }
    await page.waitForLoadState("networkidle");

    const axe = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa"]).analyze();
    for (const v of axe.violations.filter((x) => x.impact === "serious" || x.impact === "critical")) {
      // Name what failed so the fix is findable: the color pairs for contrast, the elements for anything else.
      const detail =
        v.id === "color-contrast"
          ? [...new Set(v.nodes.map((n) => n.any[0]?.data as ContrastData | undefined).filter((d) => d !== undefined).map((d) => `${d.fgColor} on ${d.bgColor} = ${d.contrastRatio}`))].join(", ")
          : v.nodes.slice(0, 3).map((n) => n.target.join(" ")).join(", ");
      problems.push(`${r.path}: a11y ${v.id} (${v.impact}) on ${v.nodes.length} node(s): ${v.help} [${detail}]`);
    }

    const overflow = await page.evaluate(() => {
      const width = document.documentElement.clientWidth;
      if (document.documentElement.scrollWidth <= width + 1) return null;
      // The outermost elements that stick out past the viewport while their parent does not.
      const wide = Array.from(document.querySelectorAll("body *")).filter((el) => el.getBoundingClientRect().right > width + 1);
      const inside = new Set(wide);
      return wide
        .filter((el) => !el.parentElement || !inside.has(el.parentElement))
        .slice(0, 3)
        .map((el) => `${el.tagName.toLowerCase()}${el.getAttribute("data-testid") ? `[data-testid=${el.getAttribute("data-testid")}]` : ""} ${Math.round(el.getBoundingClientRect().right)}px`)
        .join(", ");
    });
    if (overflow !== null) problems.push(`${r.path}: horizontal overflow at ${vp.width}px [${overflow}]`);

    const unlabeled = await page.evaluate(() =>
      Array.from(document.querySelectorAll("input:not([type=hidden]), select, textarea")).filter((el) => {
        const e = el as HTMLElement;
        const id = e.getAttribute("id");
        return !(e.getAttribute("aria-label") || e.getAttribute("aria-labelledby") || (id && document.querySelector(`label[for="${id}"]`)) || e.closest("label"));
      }).length,
    );
    if (unlabeled) problems.push(`${r.path}: ${unlabeled} form control(s) without a label`);

    const title = await page.title();
    if (!title || title === "APRON" || title.length < 3) problems.push(`${r.path}: missing or generic document title "${title}"`);

    const bg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    if (bg !== "rgb(0, 0, 0)") problems.push(`${r.path}: body background is ${bg}, expected true black`);

    const text = await page.getByRole("main").innerText().catch(() => "");
    if (text.includes("\u2014")) problems.push(`${r.path}: em dash in rendered copy`);

    // #620: the API rounds and the web formatter only groups, so no raw storage-scale Decimal reaches the screen.
    const raw = text.match(/\d\.\d{5,}/gu);
    if (raw) problems.push(`${r.path}: number with more than 4 fractional digits [${raw.slice(0, 3).join(", ")}]`);

    // #621: a person reads names and references, not database ids. A draft's subject line is
    // the email as it will be sent, and it carries the negotiation id that links the supplier's
    // reply back (#232, #785), so it is left out of this check.
    const subjects = await page.getByTestId("draft-subject").allInnerTexts();
    const idText = subjects.reduce((rest, subject) => rest.replace(subject, ""), text);
    const uuid = idText.match(/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/giu);
    if (uuid) problems.push(`${r.path}: database id in rendered text [${uuid.slice(0, 3).join(", ")}]`);

    // A page with nothing in the tab order (the plain-text privacy policy) has no focus ring to show.
    const focusable = await page.locator('a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])').count();
    await page.keyboard.press("Tab");
    const focusVisible = await page.evaluate(() => {
      const el = document.activeElement as HTMLElement | null;
      if (!el || el === document.body) return false;
      const s = getComputedStyle(el);
      return s.outlineStyle !== "none" || s.boxShadow !== "none";
    });
    if (focusable > 0 && !focusVisible) problems.push(`${r.path}: no visible focus ring after Tab`);
  }
  expect(problems).toEqual([]);
}

// NYLAS_ENABLED is false on the local stack, so GET /mailboxes answers 404 feature_disabled by design and both
// setup screens render their "mailbox sync is off" state instead.
function allowMailboxSyncOff(allow: (status: number, path: RegExp) => void): void {
  allow(404, /^\/mailboxes$/);
}

test.describe("polish", () => {
  for (const vp of VIEWPORTS) {
    test(`buyer at ${vp.name}: accessibility, overflow, labels, focus, theme, copy`, async ({ buyer, allow }) => {
      allowMailboxSyncOff(allow);
      // Settings are admin-read (issue 023): the setup screens' GET /settings is a 403 for a buyer by design.
      allow(403, /^\/settings$/);
      await sweep(buyer, vp);
    });
    test(`admin at ${vp.name}: accessibility, overflow, labels, focus, theme, copy`, async ({ admin, allow }) => {
      allowMailboxSyncOff(allow);
      await sweep(admin, vp);
    });
  }

  test("the shell has a skip link first and navigates in place with the current page marked", async ({ buyer }) => {
    await buyer.setViewportSize({ width: 1440, height: 900 });
    await buyer.goto("/");
    await expect(buyer.getByTestId("app-shell")).toBeVisible();
    await buyer.keyboard.press("Tab");
    const skip = buyer.getByRole("link", { name: "Skip to content" });
    await expect(skip).toBeFocused();
    await buyer.keyboard.press("Enter");
    await expect(buyer.getByRole("main")).toBeFocused();

    // A full document load would drop this marker; client navigation keeps it.
    await buyer.evaluate(() => {
      (window as unknown as { __apronNoReload?: boolean }).__apronNoReload = true;
    });
    const nav = buyer.getByRole("navigation", { name: "Primary navigation" });
    await nav.getByRole("link", { name: "Suppliers" }).click();
    await expect(buyer).toHaveURL(/\/suppliers$/);
    await expect(nav.getByRole("link", { name: "Suppliers" })).toHaveAttribute("aria-current", "page");
    await expect(buyer.getByRole("heading", { level: 1, name: "Suppliers" })).toBeFocused();
    expect(await buyer.evaluate(() => (window as unknown as { __apronNoReload?: boolean }).__apronNoReload)).toBe(true);
  });

  test("every table with more than 50 rows paginates and keeps filters in the URL", async ({ buyer, buyerApi }) => {
    // The documents list is the only paginated table (50 per page, DocumentsTable). The filter is chosen in
    // the UI and must survive in the URL through paging and a reload; the row count must match the API. The
    // source filter is stable while the worker moves statuses along. The seed has two (email) documents, so
    // the paging branch needs a seed table over 50 rows before it runs.
    const { total } = await buyerApi.json<{ total: number }>("GET", "/documents?source=email&limit=1");
    expect(total, "the seed has email documents to filter").toBeGreaterThan(0);

    await buyer.goto("/documents");
    await buyer.locator("summary", { hasText: /^Filter/ }).click();
    await buyer.getByLabel("Source filter").selectOption("email");
    await buyer.keyboard.press("Escape");
    await expect(buyer).toHaveURL(/[?&]source=email\b/);
    const rows = buyer.getByTestId("document-row");
    await expect(rows).toHaveCount(Math.min(total, 50));

    const more = buyer.getByRole("button", { name: "More documents" });
    if (total > 50) {
      await more.click();
      await expect(rows).toHaveCount(Math.min(total, 100));
      await expect(buyer).toHaveURL(/[?&]source=email\b/);
    } else {
      await expect(more, "no pager when everything fits on one page").toHaveCount(0);
    }

    await buyer.reload();
    await expect(buyer.getByLabel("Source filter")).toHaveValue("email");
    await expect(rows).toHaveCount(Math.min(total, 50));
  });

  test("loading and error states exist for every data block on the overview", async ({ buyer, allow }) => {
    allow(503, /\/savings\/summary$/);
    await buyer.route("**/savings/summary", (route) => route.fulfill({ status: 503, contentType: "application/problem+json", body: JSON.stringify({ type: "unavailable", title: "Unavailable", status: 503 }) }));
    await buyer.goto("/");
    await expect(buyer.getByRole("region", { name: "Savings KPIs" }).getByRole("alert")).toBeVisible();
    await expect(buyer.getByRole("region", { name: "Needs you" })).toBeVisible();
  });
});
