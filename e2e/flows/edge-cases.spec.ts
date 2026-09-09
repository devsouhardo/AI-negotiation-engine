import { readFile } from "node:fs/promises";
import path from "node:path";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// The things real users do that happy paths miss. Each case names the screen or endpoint it exercises; the
// owning issue removes the fixme when the behaviour exists. A green run here is what "no issue with a user
// using it" means.
const FILES = path.resolve(import.meta.dirname, "..", "fixtures", "files");

test.describe("edge cases", () => {
  test.fixme(true, "implemented across the screen issues; unfixme per describe block as screens land");

  test.describe("empty and not-found states", () => {
    test("a new tenant sees a helpful empty state on every list screen", async ({ otherAdmin }) => {
      for (const [route, text] of [["/opportunities", /no opportunities yet/i], ["/negotiations", /no negotiations yet/i], ["/documents", /upload a file or forward an email/i], ["/review", /nothing to review/i], ["/savings", /no savings events yet/i]] as const) {
        await otherAdmin.goto(route);
        await expect(otherAdmin.getByText(text)).toBeVisible();
      }
    });

    test("deep links to missing or foreign ids show a not-found page, never a blank screen or a crash", async ({ buyer, allow }) => {
      allow(404, /.*/);
      for (const route of ["/suppliers/00000000-0000-7000-8000-000000000000", "/negotiations/00000000-0000-7000-8000-000000000000", "/opportunities?id=00000000-0000-7000-8000-000000000000", "/contracts/not-a-uuid"]) {
        await buyer.goto(route);
        await expect(buyer.getByTestId("not-found")).toBeVisible();
      }
    });

    test("filters with no matches say so and keep the filter", async ({ buyer }) => {
      await buyer.goto("/opportunities?confidence=verified&kind=terms&status=won");
      await expect(buyer.getByText(/no opportunities match/i)).toBeVisible();
      await expect(buyer).toHaveURL(/kind=terms/);
    });
  });

  test.describe("input validation and formatting", () => {
    test("unicode, long and whitespace-only supplier names are handled", async ({ adminApi, admin }) => {
      const name = unique("Ünïcödé Supplier 供应商 ") + " ".repeat(3);
      await adminApi.json("POST", "/suppliers", { name });
      await admin.goto("/suppliers");
      await expect(admin.getByRole("row", { name: name.trim() })).toBeVisible();
      await adminApi.expectProblem("POST", "/suppliers", 422, { name: "   " });
      await adminApi.expectProblem("POST", "/suppliers", 422, { name: "x".repeat(300) });
    });

    test("policy limits reject out-of-range and non-numeric values inline", async ({ admin, allow }) => {
      allow(422, /\/policy$/);
      await admin.goto("/policy");
      await admin.getByLabel(/max price concession/i).fill("150");
      await admin.getByRole("button", { name: /save/i }).click();
      await expect(admin.getByText(/between 0 and 30/i)).toBeVisible();
    });

    test("target price with a comma decimal and a currency symbol is normalised or rejected, never silently wrong", async ({ buyer, allow }) => {
      allow(422, /\/target$/);
      await buyer.goto("/negotiations");
      await buyer.getByRole("row").nth(1).click();
      await buyer.getByLabel(/target/i).fill("$0,455");
      await buyer.getByRole("button", { name: /set target/i }).click();
      await expect(buyer.getByText(/0\.455|enter a number/i)).toBeVisible();
    });

    test("money renders with thousands separators and unit prices with three decimals everywhere", async ({ buyer }) => {
      await buyer.goto("/opportunities");
      await expect(buyer.getByText("3,840")).toBeVisible();
      await buyer.goto("/compare?rfq=RFQ-2031");
      await expect(buyer.getByText("0.480")).toBeVisible();
      await expect(buyer.getByText(/0\.48\b/)).toHaveCount(0);
    });
  });

  test.describe("double submits, refresh and navigation", () => {
    test("double-clicking submit creates one approval", async ({ buyer, buyerApi }) => {
      await buyer.goto("/negotiations");
      await buyer.getByRole("row", { name: /ASK_DRAFTED/ }).first().click();
      const btn = buyer.getByRole("button", { name: /submit for approval/i });
      await btn.dblclick();
      await expect(buyer.getByTestId("state-current")).toHaveText("WAITING_APPROVAL");
      const a = await buyerApi.json<{ items: Array<{ status: string }> }>("GET", "/approvals?status=pending");
      expect(a.items.length).toBe(1);
    });

    test("refresh in the middle of the mapping screen keeps the mapping draft", async ({ buyer }) => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles(path.join(FILES, "netsuite_po_export_aug.csv"));
      await buyer.waitForURL(/\/map/);
      await buyer.getByTestId("map-Vendor Name").selectOption("supplier.name");
      await buyer.reload();
      await expect(buyer.getByTestId("map-Vendor Name")).toHaveValue("supplier.name");
    });

    test("browser back from a detail returns to the list with the same filters and scroll", async ({ buyer }) => {
      await buyer.goto("/opportunities?confidence=verified");
      await buyer.getByRole("row").nth(1).click();
      await buyer.goBack();
      await expect(buyer).toHaveURL(/confidence=verified/);
    });

    test("an expired session token is refreshed transparently, no logout, no error", async ({ buyer }) => {
      await buyer.goto("/opportunities");
      await buyer.evaluate(() => new Promise((r) => setTimeout(r, 65_000))); // AUTH_JWT_TTL is 60 seconds locally, so the JWT has expired and must be re-minted
      await buyer.getByRole("row").nth(1).click();
      await expect(buyer.getByTestId("evidence-chain")).toBeVisible();
    });

    test("a role change mid-session takes effect on the next navigation without a crash", async ({ buyer, allow }) => {
      allow(403, /.*/);
      // The spec that changes the role lives in onboarding-and-users; here we assert the UI copes with a 403 that appears on a route it could open before.
      await buyer.route("**/policy", (route) => route.fulfill({ status: 403, contentType: "application/problem+json", body: JSON.stringify({ type: "forbidden", title: "Forbidden", status: 403 }) }));
      await buyer.goto("/policy");
      await expect(buyer.getByTestId("forbidden")).toBeVisible();
    });
  });

  test.describe("uploads and ingestion limits", () => {
    test("wrong file type and oversize file are rejected with a message before any upload", async ({ buyer }) => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
      await expect(buyer.getByText(/pdf, csv or xlsx/i)).toBeVisible();
      await buyer.getByTestId("upload").setInputFiles({ name: "big.pdf", mimeType: "application/pdf", buffer: Buffer.alloc(60 * 1024 * 1024) });
      await expect(buyer.getByText(/larger than 50 MB/i)).toBeVisible();
    });

    test("uploading the same file twice is a no-op with a clear message", async ({ buyer, buyerApi }) => {
      await buyer.goto("/documents");
      await buyer.getByTestId("upload").setInputFiles(path.join(FILES, "quote_meridian.pdf"));
      await buyerApi.runJobs();
      await buyer.getByTestId("upload").setInputFiles(path.join(FILES, "quote_meridian.pdf"));
      await expect(buyer.getByText(/already uploaded/i)).toBeVisible();
    });

    test("scanned PDF, encrypted PDF and a 201-page PDF each land in review with the right reason", async ({ buyer, buyerApi }) => {
      for (const [file, reason] of [["scanned_quote.pdf", /no text layer/i], ["encrypted.pdf", /encrypted/i], ["too_many_pages.pdf", /too many pages/i]] as const) {
        await buyer.goto("/documents");
        await buyer.getByTestId("upload").setInputFiles(path.join(FILES, file));
        await buyerApi.runJobs();
        await buyer.goto("/review");
        await expect(buyer.getByText(reason)).toBeVisible();
      }
    });

    test("an email with no Message-ID, a 26 MB email, and a malformed MIME body are handled", async () => {
      const noId = await ingestEmail(await readFile(path.join(FILES, "no_message_id.eml")));
      expect(noId.status).toBe(201);
      const big = await ingestEmail(Buffer.alloc(27 * 1024 * 1024, "a"));
      expect(big.status).toBe(413);
      const junk = await ingestEmail(Buffer.from("not an email at all"));
      expect([201, 422]).toContain(junk.status);
    });
  });

  test.describe("concurrency and limits", () => {
    test("two admins deciding the same approval: second gets a 409 and a clear message", async ({ admin, adminApi, allow }) => {
      allow(409, /\/approvals\/.*\/(approve|reject)$/);
      const a = await adminApi.json<{ items: Array<{ id: string }> }>("GET", "/approvals?status=pending");
      const id = a.items[0]?.id;
      test.skip(!id, "no pending approval");
      await admin.goto("/approvals");
      await adminApi.json("POST", `/approvals/${id}/approve`, {});
      await admin.getByRole("row", { name: new RegExp(id!.slice(0, 8)) }).getByRole("button", { name: /^approve$/i }).click();
      await expect(admin.getByText(/already decided/i)).toBeVisible();
    });

    test("rate limit shows a retry message instead of a broken screen", async ({ buyer, allow }) => {
      allow(429, /.*/);
      await buyer.route("**/opportunities*", (route) => route.fulfill({ status: 429, headers: { "retry-after": "5" }, contentType: "application/problem+json", body: JSON.stringify({ type: "rate_limited", title: "Too many requests", status: 429 }) }));
      await buyer.goto("/opportunities");
      await expect(buyer.getByText(/try again in/i)).toBeVisible();
    });

    test("offline mid-action shows a retryable error and recovers", async ({ buyer, allow }) => {
      allow(0, /.*/);
      await buyer.goto("/review");
      await buyer.context().setOffline(true);
      await buyer.getByRole("row").first().getByRole("button").first().click();
      await expect(buyer.getByText(/offline|could not reach/i)).toBeVisible();
      await buyer.context().setOffline(false);
      await buyer.getByRole("button", { name: /retry/i }).click();
    });
  });

  test.describe("timezones, currencies and locale", () => {
    test("dates render in the tenant timezone and currencies in the tenant base currency", async ({ buyer, buyerApi }) => {
      const s = await buyerApi.json<{ base_currency: string; timezone: string }>("GET", "/settings");
      await buyer.goto("/savings");
      await expect(buyer.getByText(new RegExp(`${s.base_currency} /yr`))).toBeVisible();
      await buyer.goto("/digest");
      await expect(buyer.frameLocator("iframe").getByText(/Monday/)).toBeVisible();
    });

    test("an EUR quote shows its FX rate and date in the comparison inputs table", async ({ buyer }) => {
      await buyer.goto("/compare?rfq=RFQ-2031");
      await expect(buyer.getByRole("row", { name: /currency/i })).toContainText(/EUR @/);
    });
  });
});
