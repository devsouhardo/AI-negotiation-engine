import { writeFile } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";
import { test, expect } from "../fixtures";
import { Api, ingestEmail, unique } from "../helpers/api";
import { memberIdByEmail, organizationIdByName, setOrganizationRole } from "../helpers/auth";
import { account, env } from "../helpers/env";
import { DocumentsPage } from "./pages/documents";
import { MappingPage } from "./pages/mapping";

// The things real users do that happy paths miss. Tests in this file share the seeded Harbor Fresh tenant in
// order (the file starts from a reseed); the Nordic tenant (otherAdmin) is only read, never written.
const FIXTURES = path.resolve(import.meta.dirname, "fixtures");
const MISSING_ID = "00000000-0000-7000-8000-000000000000";

type Negotiation = { id: string; state: string; supplier_name: string | null; target_price: string | null };
type Approval = { id: string; status: string; subject_summary: string | null };
type Me = { role: "admin" | "buyer" };

// The API as the user signed in on this page: a JWT minted from the page's session per request, so a role
// change shows up at once instead of waiting out a cached token.
function pageApi(page: Page): Api {
  return new Api(() => page.evaluate(async () => ((await (await fetch("/api/auth/token")).json()) as { token: string }).token));
}

// The seed's open Meridian gloves negotiation, started from its verified opportunity when none exists yet.
async function meridianNegotiation(api: Api): Promise<Negotiation> {
  const negotiations = await api.json<{ items: Negotiation[] }>("GET", "/negotiations");
  const open = negotiations.items.find((n) => /Meridian/i.test(n.supplier_name ?? "") && n.state !== "CLOSED");
  if (open !== undefined) return open;
  const opportunities = await api.json<{ items: Array<{ id: string; supplier: { name: string } }> }>("GET", "/opportunities?status=open");
  const meridian = opportunities.items.find((o) => /Meridian/i.test(o.supplier.name));
  if (meridian === undefined) throw new Error("No open Meridian opportunity in the seed");
  return api.json<Negotiation>("POST", `/opportunities/${meridian.id}/negotiate`);
}

function isApi(url: URL, pathname: RegExp): boolean {
  return url.origin === new URL(env.apiUrl).origin && pathname.test(url.pathname);
}

test.describe("edge cases", () => {
  test.describe("empty and not-found states", () => {
    test("a new tenant sees an empty state on every list screen", async ({ otherAdmin, otherAdminApi }) => {
      expect((await otherAdminApi.json<{ total: number }>("GET", "/opportunities")).total).toBe(0);
      for (const [route, text] of [
        ["/opportunities", /no opportunities match these filters/i],
        ["/negotiations", /no negotiations yet/i],
        ["/documents", /no documents yet/i],
        ["/review", /nothing to check/i],
        ["/savings", /no savings yet/i],
      ] as const) {
        await otherAdmin.goto(route);
        await expect(otherAdmin.getByRole("main").getByText(text)).toBeVisible();
      }
    });

    test("deep links to missing or foreign ids show a not-found state, never a blank screen or a crash", async ({ buyer, otherAdmin, buyerApi, allow }) => {
      // Deliberate: every route below asks the API for an id that does not exist in the caller's tenant.
      allow(404, /^\/(suppliers|items|negotiations|opportunities|contracts|documents|rfqs)(\/|$)/);
      allow(422, /^\/(suppliers|items|negotiations|contracts|documents|rfqs|compare)(\/|$)/);
      // Suppliers and contracts open their record beside the list, so an old link says so in the record.
      for (const [route, noun] of [
        [`/suppliers/${MISSING_ID}`, "supplier"],
        ["/suppliers/not-a-uuid", "supplier"],
        [`/contracts/${MISSING_ID}`, "contract"],
        ["/contracts/not-a-uuid", "contract"],
      ] as const) {
        await buyer.goto(route);
        await expect(buyer.getByText(`This ${noun} is not in your workspace.`)).toBeVisible();
        await expect(buyer.getByRole("link", { name: `Back to ${noun}s` })).toBeVisible();
        await expect(buyer.getByTestId("app-shell")).toBeVisible();
      }
      const detailRoutes = [
        `/items/${MISSING_ID}`,
        "/items/not-a-uuid",
        `/negotiations/${MISSING_ID}`,
        "/negotiations/not-a-uuid",
        `/documents/${MISSING_ID}/map`,
        "/documents/not-a-uuid/map",
        "/compare?rfqId=not-a-uuid",
      ];
      for (const route of detailRoutes) {
        await buyer.goto(route);
        await expect(buyer.getByRole("alert")).toHaveText("Not found");
        await expect(buyer.getByRole("heading", { name: "Not found" })).toBeVisible();
        await expect(buyer.getByRole("link", { name: /^Back to / })).toBeVisible();
        await expect(buyer.getByTestId("app-shell")).toBeVisible();
      }

      await buyer.goto(`/opportunities?id=${MISSING_ID}`);
      await expect(buyer.getByRole("alert")).toHaveText("Not found");
      await expect(buyer.getByTestId("app-shell")).toBeVisible();

      // A real Harbor Fresh supplier is foreign to Nordic: the same not-found state, not its data.
      const apex = (await buyerApi.json<{ items: Array<{ id: string; name: string }> }>("GET", "/suppliers")).items.find((s) => s.name.startsWith("Apex"));
      if (apex === undefined) throw new Error("Seed supplier Apex was not found");
      await otherAdmin.goto(`/suppliers/${apex.id}`);
      await expect(otherAdmin.getByText("This supplier is not in your workspace.")).toBeVisible();
      await expect(otherAdmin.getByRole("link", { name: "Back to suppliers" })).toBeVisible();
      await expect(otherAdmin.getByText(apex.name)).toHaveCount(0);
    });

    test("filters with no matches say so and keep the filter", async ({ buyer, buyerApi }) => {
      const none = await buyerApi.json<{ items: unknown[] }>("GET", "/opportunities?confidence=verified&kind=terms&status=won");
      expect(none.items).toHaveLength(0);
      await buyer.goto("/opportunities");
      await expect(buyer.getByRole("row", { name: /Meridian/i })).toBeVisible();
      await buyer.getByLabel("Confidence filter").selectOption("verified");
      await buyer.getByLabel("Kind filter").selectOption("terms");
      await buyer.getByLabel("Status filter").selectOption("won");
      await expect(buyer.getByText(/no opportunities match these filters/i)).toBeVisible();
      await expect(buyer.getByLabel("Confidence filter")).toHaveValue("verified");
      await expect(buyer.getByLabel("Kind filter")).toHaveValue("terms");
      await expect(buyer.getByLabel("Status filter")).toHaveValue("won");
    });
  });

  test.describe("input validation and formatting", () => {
    test("unicode, long and whitespace-only supplier names are handled", async ({ adminApi, admin }) => {
      const name = unique("Ünïcödé Supplier 供应商");
      const created = await adminApi.json<{ id: string; name: string }>("POST", "/suppliers", { name: `${name}   ` });
      expect(created.name.trim()).toBe(name);
      await admin.goto("/suppliers");
      // A new supplier has no spend yet, so it sits in the folded group a search opens.
      await admin.getByLabel("Search suppliers").fill(name);
      await expect(admin.getByRole("row", { name: new RegExp(name) })).toBeVisible();
      await adminApi.expectProblem("POST", "/suppliers", 422, { name: "   " });
      await adminApi.expectProblem("POST", "/suppliers", 422, { name: "x".repeat(300) });
    });

    test("policy limits reject out-of-range and non-numeric values", async ({ admin, adminApi }) => {
      await admin.goto("/policy");
      const slider = admin.getByLabel(/max price concession ask/i);
      await expect(slider).toHaveValue("12");
      // The limit is a native range input: a value outside 0 to 30 is clamped by the control itself.
      for (const [typed, shown] of [["150", "30"], ["-5", "0"]] as const) {
        await slider.evaluate((element, value) => {
          const input = element as HTMLInputElement;
          Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")?.set?.call(input, value);
          input.dispatchEvent(new Event("input", { bubbles: true }));
        }, typed);
        await expect(slider).toHaveValue(shown);
        await expect(admin.getByTestId("policy-limit-max_concession_pct")).toContainText(`${shown}%`);
      }
      // The API is the real boundary: out-of-range and non-numeric limits are problem details, nothing stored.
      await adminApi.expectProblem("PUT", "/policy", 422, { max_concession_pct: "150" });
      await adminApi.expectProblem("PUT", "/policy", 422, { max_concession_pct: "abc" });
      expect(Number((await adminApi.json<{ max_concession_pct: string }>("GET", "/policy")).max_concession_pct)).toBe(12);
    });

    test("money renders with thousands separators and unit prices with three decimals", async ({ buyer, buyerApi }) => {
      const opportunities = await buyerApi.json<{ items: Array<{ title: string; identified_savings: string | null }> }>("GET", "/opportunities?status=open");
      const gloves = opportunities.items.find((o) => /Meridian/i.test(o.title));
      if (gloves?.identified_savings == null) throw new Error("Seed Meridian opportunity has no identified saving");
      const whole = gloves.identified_savings.split(".")[0] ?? "";
      expect(Number(whole)).toBeGreaterThanOrEqual(1000);
      await buyer.goto("/opportunities");
      await expect(buyer.getByRole("row", { name: /Meridian/i })).toContainText(whole.replace(/\B(?=(\d{3})+(?!\d))/g, ","));

      const rfq = (await buyerApi.json<{ items: Array<{ id: string; title: string }> }>("GET", "/rfqs")).items.find((r) => r.title.startsWith("RFQ-2031"));
      if (rfq === undefined) throw new Error("Seed RFQ-2031 was not found");
      await buyer.goto(`/compare?rfqId=${rfq.id}`);
      const table = buyer.getByTestId("compare-table");
      await expect(table.getByRole("row", { name: /Apex Packaging Co/ })).toContainText("0.480");
      await expect(table.getByText(/0\.48\b/)).toHaveCount(0);
    });

    test("target price with a comma decimal and a currency symbol is rejected, never silently wrong", async ({ buyer, buyerApi, allow }) => {
      // Deliberate: the API refuses "$0,455" with a 422 problem.
      allow(422, /\/negotiations\/[^/]+\/target$/);
      const negotiation = await meridianNegotiation(buyerApi);
      expect(negotiation.state).toBe("INITIATED");
      await buyer.goto(`/negotiations/${negotiation.id}`);
      await buyer.getByLabel("Target price").fill("$0,455");
      await buyer.getByLabel("Walk-away price").fill("0,475");
      await buyer.getByRole("button", { name: /^set target$/i }).click();
      await expect(buyer.getByRole("alert")).toHaveText("Validation error");
      await expect(buyer.getByTestId("state-current")).toHaveText("INITIATED");
      const stored = await buyerApi.json<Negotiation>("GET", `/negotiations/${negotiation.id}`);
      expect(stored).toMatchObject({ state: "INITIATED", target_price: null });
    });
  });

  test.describe("double submits, refresh and navigation", () => {
    test("double-clicking submit creates one approval", async ({ buyer, buyerApi }) => {
      const negotiation = await meridianNegotiation(buyerApi);
      await buyerApi.json("POST", `/negotiations/${negotiation.id}/target`, { target_price: "0.455", walk_away_price: "0.475" });
      await buyerApi.json("POST", `/negotiations/${negotiation.id}/draft`);
      await buyer.goto(`/negotiations/${negotiation.id}`);
      await expect(buyer.getByTestId("state-current")).toHaveText("ASK_DRAFTED");
      await buyer.getByRole("button", { name: /submit for approval/i }).dblclick();
      await expect(buyer.getByTestId("state-current")).toHaveText("WAITING_APPROVAL");
      const pending = await buyerApi.json<Approval[]>("GET", "/approvals?status=pending");
      expect(pending.filter((a) => /Meridian/i.test(a.subject_summary ?? ""))).toHaveLength(1);
      expect((await buyerApi.json<Negotiation>("GET", `/negotiations/${negotiation.id}`)).state).toBe("WAITING_APPROVAL");
    });

    test("refresh in the middle of the mapping screen keeps the mapping draft", async ({ admin }) => {
      const documents = new DocumentsPage(admin);
      const mapping = new MappingPage(admin);
      const invoiceCsv = path.join(FIXTURES, "invoice_meridian_0468.csv");

      await documents.goto();
      const documentId = await documents.upload(invoiceCsv);
      await documents.waitForMapRedirect();
      await expect(admin).toHaveURL(new RegExp(`/documents/${documentId}/map$`));

      await admin.getByLabel("Template").selectOption("invoice");
      await mapping.mapColumn("Invoice number", "Invoice Number");
      await mapping.mapColumn("Issue date", "Invoice Date");
      await mapping.mapColumn("Supplier name", "Vendor");
      await mapping.mapColumn("Description", "Description");
      await mapping.mapColumn("Quantity", "Qty");
      await mapping.mapColumn("Unit price", "Rate");
      await mapping.mapColumn("Currency", "Currency");
      await mapping.chooseTaxConvention("exclusive");
      const mappingName = "Draft persistence test mapping";
      await mapping.setMappingName(mappingName);
      await expect(admin.getByRole("button", { name: /^start import$/i })).toBeEnabled();

      await admin.reload();

      await expect(admin.getByLabel("Template")).toHaveValue("invoice");
      await expect(admin.getByLabel("Map Invoice number", { exact: true })).toHaveValue("Invoice Number");
      await expect(admin.getByLabel("Map Issue date", { exact: true })).toHaveValue("Invoice Date");
      await expect(admin.getByLabel("Map Supplier name", { exact: true })).toHaveValue("Vendor");
      await expect(admin.getByLabel("Map Description", { exact: true })).toHaveValue("Description");
      await expect(admin.getByLabel("Map Quantity", { exact: true })).toHaveValue("Qty");
      await expect(admin.getByLabel("Map Unit price", { exact: true })).toHaveValue("Rate");
      await expect(admin.getByLabel("Map Currency", { exact: true })).toHaveValue("Currency");
      await expect(admin.getByRole("radio", { name: /^exclusive\b/i })).toBeChecked();
      await expect(admin.getByLabel("Mapping name")).toHaveValue(mappingName);
      await expect(admin.getByRole("button", { name: /^start import$/i })).toBeEnabled();
    });

    test("browser back from a linked screen returns to the list with the same filters", async ({ buyer, buyerApi }) => {
      const quarantined = await buyerApi.json<{ items: Array<{ id: string }> }>("GET", "/documents?status=quarantined");
      expect(quarantined.items.length).toBeGreaterThan(0);
      await buyer.goto("/documents");
      await buyer.locator("summary", { hasText: /^Filter/ }).click();
      await buyer.getByLabel("Status filter").selectOption("quarantined");
      await buyer.keyboard.press("Escape");
      await expect(buyer).toHaveURL(/status=quarantined/);
      const rows = buyer.getByTestId("document-row");
      await expect(rows).toHaveCount(quarantined.items.length);
      await rows.first().getByRole("link", { name: "Review sender" }).click();
      await buyer.waitForURL(/\/review/);
      await buyer.goBack();
      await expect(buyer).toHaveURL(/\/documents\?status=quarantined/);
      await expect(buyer.getByLabel("Status filter")).toHaveValue("quarantined");
      await expect(rows).toHaveCount(quarantined.items.length);
    });

    test("an expired session token is re-minted transparently, no logout, no error", async ({ buyer }) => {
      // Instead of sleeping, the page's clock jumps past the JWT's lifetime (AUTH_JWT_TTL: 60 s in Doppler dev,
      // the 900 s default in CI), read from the token the app minted, so its cached JWT is expired from its
      // point of view and the next request must mint a fresh one.
      await buyer.clock.install();
      const firstToken = buyer.waitForResponse((response) => new URL(response.url()).pathname === "/api/auth/token");
      const firstList = buyer.waitForResponse((response) => isApi(new URL(response.url()), /^\/opportunities$/));
      await buyer.goto("/opportunities");
      expect((await firstList).status()).toBe(200);
      const { token } = (await (await firstToken).json()) as { token: string };
      const { iat, exp } = JSON.parse(Buffer.from(token.split(".")[1] ?? "", "base64url").toString("utf8")) as { iat: number; exp: number };
      await buyer.clock.fastForward((exp - iat + 5) * 1000);
      const minted = buyer.waitForRequest((request) => new URL(request.url()).pathname === "/api/auth/token");
      // All statuses, so the Meridian row shows whether or not an earlier test started its negotiation.
      const listed = buyer.waitForResponse((response) => {
        const url = new URL(response.url());
        return isApi(url, /^\/opportunities$/) && !url.searchParams.has("status");
      });
      await buyer.getByLabel("Status filter").selectOption({ label: "All statuses" });
      await minted;
      expect((await listed).status()).toBe(200);
      await expect(buyer.getByTestId("app-shell")).toBeVisible();
      await expect(buyer.getByRole("row", { name: /Meridian/i })).toBeVisible();
    });

    test("a role change mid-session takes effect on the next navigation without a crash", async ({ buyer, admin }) => {
      const cookie = (await admin.context().cookies()).map((c) => `${c.name}=${c.value}`).join("; ");
      const orgId = await organizationIdByName(cookie, env.orgName);
      const memberId = await memberIdByEmail(cookie, orgId, account("buyer").email);
      const readOnly = buyer.getByText(/only an admin can change policy/i);
      const save = buyer.getByRole("button", { name: "Save", exact: true });

      await buyer.goto("/policy");
      await expect(readOnly).toBeVisible();
      // The seeded buyer is promoted for the length of this test only; finally puts the role back.
      try {
        await setOrganizationRole(cookie, orgId, memberId, "admin");
        await buyer.goto("/policy");
        await expect(save).toBeVisible();
        expect((await pageApi(buyer).json<Me>("GET", "/me")).role).toBe("admin");
      } finally {
        await setOrganizationRole(cookie, orgId, memberId, "member");
      }
      await buyer.goto("/policy");
      await expect(readOnly).toBeVisible();
      await expect(save).toHaveCount(0);
      expect((await pageApi(buyer).json<Me>("GET", "/me")).role).toBe("buyer");
    });
  });

  test.describe("uploads and ingestion limits", () => {
    test("wrong file type and oversize file are rejected with a message before any upload", async ({ buyer, allow }, testInfo) => {
      // Deliberate: the type is refused in the browser and the size by the presign request, so no bytes are sent.
      allow(415, /^\/uploads$/);
      allow(413, /^\/uploads$/);
      const puts: string[] = [];
      buyer.on("request", (request) => {
        if (request.method() === "PUT") puts.push(request.url());
      });
      // Just over the 50 MiB limit; written to disk because setInputFiles refuses buffers that large.
      const big = testInfo.outputPath("big.pdf");
      await writeFile(big, Buffer.alloc(50 * 1024 * 1024 + 1));

      await buyer.goto("/documents");
      await buyer.getByRole("button", { name: /upload document/i }).click();
      const input = buyer.getByLabel("Upload file");
      await input.setInputFiles({ name: "notes.txt", mimeType: "text/plain", buffer: Buffer.from("hello") });
      await expect(buyer.getByRole("alert")).toHaveText("This file type is not supported. Upload PDF, CSV, XLSX or EML.");
      await input.setInputFiles(big);
      await expect(buyer.getByRole("alert")).toHaveText("The upload exceeds the 50 MiB limit");
      expect(puts).toEqual([]);
    });

    test("uploading the same file twice is a no-op with a clear message", async ({ buyer, buyerApi }) => {
      const filename = `${unique("edge-duplicate")}.pdf`;
      const file = { name: filename, mimeType: "application/pdf", buffer: Buffer.from(`%PDF-1.4\n% ${filename}\n%%EOF\n`) };
      const documents = new DocumentsPage(buyer);
      await documents.goto();
      await buyer.getByRole("button", { name: /upload document/i }).click();
      await buyer.getByLabel("Upload file").setInputFiles(file);
      await expect(documents.row(new RegExp(filename))).toBeVisible();

      await buyer.getByRole("button", { name: /upload document/i }).click();
      await buyer.getByLabel("Upload file").setInputFiles(file);
      await expect(buyer.getByText(/already uploaded as/i)).toBeVisible();
      const listed = await buyerApi.json<{ items: Array<{ filename: string | null }> }>("GET", "/documents?source=upload&limit=200");
      expect(listed.items.filter((d) => d.filename === filename)).toHaveLength(1);
    });

    test("scanned PDF, encrypted PDF and a 201-page PDF each land in review with the right reason", async ({ buyer, buyerApi }) => {
      const documents = new DocumentsPage(buyer);
      const uploaded: Array<{ id: string; file: string; reason: string }> = [];
      // Check states each reason as a plain question (lib/reviewKinds.ts), never the code.
      for (const [file, reason] of [
        ["edge-scanned.pdf", "This file is a scan with no text APRON can read"],
        ["edge-encrypted.pdf", "This file is password protected"],
        ["edge-201-pages.pdf", "This file has too many pages to read"],
      ] as const) {
        await documents.goto();
        uploaded.push({ id: await documents.upload(path.join(FIXTURES, file)), file, reason });
      }
      await buyerApi.runJobs();
      const open = await buyerApi.json<Array<{ id: string; subject_id: string }>>("GET", "/review?status=open");
      for (const { id, file, reason } of uploaded) {
        expect((await buyerApi.json<{ status: string }>("GET", `/documents/${id}`)).status).toBe("review");
        const item = open.find((i) => i.subject_id === id);
        if (item === undefined) throw new Error(`${file} has no open review item`);
        await buyer.goto(`/review?id=${item.id}`);
        await expect(buyer.getByTestId("review-detail")).toContainText(reason);
      }
    });

    test("an email with no Message-ID, a 26 MB email, and a malformed MIME body are handled", async ({ buyerApi }) => {
      const noId = await ingestEmail(
        Buffer.from(
          [
            'From: "Meridian Supplies" <quotes@meridiansupplies.example>',
            "To: procurement@harborfresh.example.com",
            `Subject: ${unique("No message id")}`,
            "Date: Tue, 22 Sep 2026 09:15:00 -0400",
            "Content-Type: text/plain; charset=utf-8",
            "",
            `A reply without a Message-ID header. ${unique("body")}`,
            "",
          ].join("\r\n"),
        ),
      );
      expect(noId.status).toBe(201);
      const { document_id } = (await noId.json()) as { document_id: string };
      expect((await buyerApi.json<{ id: string }>("GET", `/documents/${document_id}`)).id).toBe(document_id);

      const big = await ingestEmail(Buffer.alloc(27 * 1024 * 1024, "a"));
      expect(big.status).toBe(413);
      expect(big.headers.get("content-type")).toContain("application/problem+json");

      const junk = await ingestEmail(Buffer.from(`not an email at all ${unique("junk")}`));
      expect([201, 422]).toContain(junk.status);
    });
  });

  test.describe("concurrency and limits", () => {
    test("two admins deciding the same approval: the second gets a 409 and a clear message", async ({ admin, adminApi, allow }) => {
      // Deliberate: the UI decides an approval the API already decided.
      allow(409, /^\/approvals\/[^/]+\/approve$/);
      const pending = await adminApi.json<Approval[]>("GET", "/approvals?status=pending");
      const approval = pending[0];
      if (approval === undefined) throw new Error("No pending approval: the seed has one and the double-submit test adds one");
      await admin.goto("/approvals");
      const row = admin.getByTestId(`approval-row-${approval.id}`);
      await expect(row.getByRole("button", { name: "Approve" })).toBeEnabled();
      await adminApi.json("POST", `/approvals/${approval.id}/approve`, {});
      await row.getByRole("button", { name: "Approve" }).click();
      await expect(admin.getByRole("alert")).toHaveText("Approval is already decided");
      expect((await adminApi.json<Approval>("GET", `/approvals/${approval.id}`)).status).toBe("approved");
    });

    test("a rate-limited list shows the problem instead of a broken screen", async ({ buyer, allow }) => {
      // Deliberate: the API's 429 problem (per-tenant limits) is simulated on the list request.
      allow(429, /^\/opportunities$/);
      await buyer.route(
        (url) => isApi(url, /^\/opportunities$/),
        (route) => route.fulfill({ status: 429, headers: { "retry-after": "5" }, contentType: "application/problem+json", body: JSON.stringify({ type: "rate_limited", title: "Too many requests", status: 429 }) }),
      );
      await buyer.goto("/opportunities");
      await expect(buyer.getByRole("alert")).toHaveText("Too many requests");
      await expect(buyer.getByRole("heading", { name: "Opportunities" })).toBeVisible();
      await expect(buyer.getByTestId("app-shell")).toBeVisible();
    });

    test("offline mid-action holds the action and completes it when the network returns", async ({ buyer, buyerApi }) => {
      // The seed's quarantined lookalike invoice is an open review item; removing it is the action under test.
      const open = await buyerApi.json<Array<{ id: string; subject_summary: string | null }>>("GET", "/review?status=open");
      // An emailed document reads as its subject in the queue (#605).
      const item = open.find((i) => i.subject_summary === "Invoice from Apex Packaging");
      if (item === undefined) throw new Error("Seed review item for apex_pack_billing_invoice.eml was not found");
      const resolves: string[] = [];
      buyer.on("request", (request) => {
        if (request.method() === "POST" && isApi(new URL(request.url()), /^\/review\/[^/]+\/resolve$/)) resolves.push(request.url());
      });

      await buyer.goto(`/review?id=${item.id}`);
      const row = buyer.getByTestId(`review-row-${item.id}`);
      const detail = buyer.getByTestId("review-detail");
      await expect(row).toBeVisible();
      await buyer.context().setOffline(true);
      await detail.getByLabel("Dismiss reason").fill("Offline dismissal");
      await detail.getByRole("button", { name: /^Dismiss/ }).click();
      // The query client pauses a mutation while the browser is offline: the row leaves optimistically and
      // nothing is sent until the network is back.
      await expect(row).toBeHidden();
      expect(resolves).toEqual([]);

      const resolved = buyer.waitForResponse((response) => isApi(new URL(response.url()), /^\/review\/[^/]+\/resolve$/));
      await buyer.context().setOffline(false);
      expect((await resolved).status()).toBe(200);
      await expect(row).toBeHidden();
      const after = await buyerApi.json<Array<{ id: string }>>("GET", "/review?status=open");
      expect(after.some((i) => i.id === item.id)).toBe(false);
    });
  });

  test.describe("timezones, currencies and locale", () => {
    test("money renders in the tenant base currency", async ({ buyer, buyerApi, adminApi }) => {
      const { base_currency } = await adminApi.json<{ base_currency: string }>("GET", "/settings");
      expect((await buyerApi.json<{ currency: string }>("GET", "/savings/summary")).currency).toBe(base_currency);
      await buyer.goto("/savings");
      await expect(buyer.getByText(`${base_currency} a year`, { exact: false })).toBeVisible();
    });

    test("dates render in the tenant timezone", async ({ buyer, buyerApi, adminApi }) => {
      const before = await adminApi.json<{ timezone: string }>("GET", "/settings");
      // UTC+14, far enough from the seed's UTC default that a timezone bug (e.g. code
      // silently keeping UTC) produces a visibly different hour/day, not a flaky one-hour-off pass.
      const timezone = "Pacific/Kiritimati";
      await adminApi.json("PUT", "/settings", { timezone });

      const pending = await buyerApi.json<Array<{ id: string; created_at: string }>>("GET", "/approvals?status=pending");
      const approval = pending[0];
      if (approval === undefined) throw new Error("No pending approval: the seed has one and the double-submit test adds one");
      const expected = new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: timezone,
      }).format(new Date(approval.created_at));

      await buyer.goto("/approvals");
      // Scoped to this approval's own row: two approvals created in the same minute format
      // to the same medium/short string, so a page-wide getByText can match more than one.
      await expect(buyer.getByTestId(`approval-row-${approval.id}`).getByText(expected)).toBeVisible();

      // The same preset on /activity runs (#616), which used to slice the UTC string.
      const runs = await buyerApi.json<{ items: Array<{ id: string; created_at: string }> }>("GET", "/activity/runs");
      const run = runs.items[0];
      if (run !== undefined) {
        const runExpected = new Intl.DateTimeFormat(undefined, {
          dateStyle: "medium",
          timeStyle: "short",
          timeZone: timezone,
        }).format(new Date(run.created_at));
        // The list shows a clock time or a day; the open run says its full tenant date and time.
        await buyer.goto(`/activity?run=${run.id}`);
        await expect(buyer.getByTestId("run-detail")).toContainText(runExpected);
      }

      // Restore, matching the setup.spec.ts precedent of leaving shared tenant state clean.
      await adminApi.json("PUT", "/settings", { timezone: before.timezone });
    });

    test("an EUR quote shows its FX rate and date in the comparison inputs table", async ({ buyer, buyerApi }) => {
      const rfqs = await buyerApi.json<{ items: Array<{ id: string; title: string }> }>("GET", "/rfqs");
      const rfq = rfqs.items.find((r) => r.title.startsWith("RFQ-2031"));
      if (rfq === undefined) throw new Error("Seed RFQ-2031 was not found");

      // The seeded Delta Gloves EUR line needs this global ECB rate to normalize (mock: "EUR
      // @1.09 ECB 09-04"); the seed deliberately does not carry it (see harbor_fresh.py's own
      // comment), so this test inserts and cleans it up itself through the test-only router.
      const put = await buyerApi.raw("PUT", "/testing/fx-rate", { rate_date: "2026-09-04", quote: "USD", rate: "1.09" });
      if (put.status !== 204) throw new Error(`PUT /testing/fx-rate -> ${put.status}: ${await put.text()}`);
      await buyerApi.runJobs();

      try {
        await buyer.goto(`/compare?rfqId=${rfq.id}`);
        const cell = buyer.getByTestId("input-cell-Delta Gloves GmbH-currency / FX");
        await expect(cell).toHaveText("EUR @1.09 ECB 09-04");
      } finally {
        const del = await buyerApi.raw("DELETE", "/testing/fx-rate/2026-09-04/USD");
        if (del.status !== 204) throw new Error(`DELETE /testing/fx-rate -> ${del.status}: ${await del.text()}`);
      }
    });
  });
});
