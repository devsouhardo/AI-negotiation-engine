import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: three tiers, forwarded mail, quarantine. Contract for issue 75; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("email-ingestion", () => {
  test("forwarded Outlook email lands with the original supplier sender", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "implemented by issue 75");
    const res = await ingestEmail(await readFile('fixtures/files/fwd_outlook_meridian.eml')); expect(res.status).toBe(201); await buyerApi.runJobs(); await buyer.goto('/documents'); await expect(buyer.getByRole('row',{name:/quotes@meridiansupplies/})).toBeVisible();
  });

  test("duplicate message id is accepted as a no-op", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "implemented by issue 75");
    const raw = await readFile('fixtures/files/fwd_outlook_meridian.eml'); const a = await ingestEmail(raw); const b = await ingestEmail(raw); expect([a.status,b.status]).toEqual([201,200]);
  });

  test("lookalike sender is quarantined and never extracted", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "implemented by issue 75");
    const res = await ingestEmail(await readFile('fixtures/files/lookalike_apex_billing.eml')); expect(res.status).toBe(201); await buyerApi.runJobs(); await buyer.goto('/documents?status=quarantined'); await expect(buyer.getByRole('row',{name:/apex-pack-billing/})).toBeVisible();
  });

  test("bad HMAC is a 401 problem details", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "implemented by issue 75");
    // post with a wrong signature and assert 401 application/problem+json
  });

  test("setup screen shows the forwarding address and mailbox status", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/setup/email'); await expect(admin.getByTestId('ingest-address')).toContainText('@'); await expect(admin.getByText(/Gmail/)).toContainText(/pending/i);
  });

});
