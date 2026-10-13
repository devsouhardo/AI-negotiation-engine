import { test, expect } from "../fixtures";

// Flow: preview and the Monday digest switch (issues 271, 794, 797). The preview is the job's own
// rendering, shown in a sandboxed frame; the switch writes the opt-out through PUT /me/digest.
test.describe("digest", () => {
  test("preview on the seed reads like the email: header fields, then the waiting block", async ({ buyer, buyerApi }) => {
    await buyer.goto("/digest");
    const subject = buyer.getByTestId("digest-subject");
    await expect(subject).toContainText(/saving.* worth .* a year/);
    // The week the digest reports, as dates.
    await expect(buyer.getByText(/^[A-Z][a-z]{2} \d{1,2}(, \d{4})? to [A-Z][a-z]{2} \d{1,2}, \d{4}$/)).toBeVisible();
    const frame = buyer.frameLocator('iframe[title="Weekly digest preview"]');
    await expect(frame.getByText(/^About .* a year$/).first()).toBeVisible();
    await expect(frame.getByRole("link", { name: "Review in APRON" }).first()).toBeVisible();
    await expect(frame.getByText(/Waiting on you/)).toBeVisible();
    await expect(frame.getByText(/Realized this month/)).toBeVisible();

    // The frame shows what the API renders: the same saving count in the subject line.
    const preview = await buyerApi.json<{ subject: string }>("GET", "/digest/preview/json");
    await expect(subject).toHaveText(preview.subject);
  });

  test("the Monday digest switch persists and says when the next one goes out", async ({ buyer, buyerApi }) => {
    await buyer.goto("/digest");
    const toggle = buyer.getByRole("switch", { name: "Send me the Monday digest" });
    await toggle.uncheck();
    await expect(buyer.getByText("Off. You will not receive the Monday digest.")).toBeVisible();
    // The note flips before the save lands, so poll the server.
    await expect.poll(async () => (await buyerApi.json<{ digest_opt_out: boolean }>("GET", "/me/digest")).digest_opt_out).toBe(true);

    await toggle.check();
    await expect(buyer.getByText(/^Next: Monday \w+ \d+, 07:00, to /)).toBeVisible();
    await expect.poll(async () => (await buyerApi.json<{ digest_opt_out: boolean }>("GET", "/me/digest")).digest_opt_out).toBe(false);
  });

  test("send test is admin only and reports the outcome", async ({ admin, buyer, adminApi }) => {
    await buyer.goto("/digest");
    await expect(buyer.getByRole("switch", { name: "Send me the Monday digest" })).toBeVisible();
    await expect(buyer.getByRole("button", { name: /send test to me/i })).toHaveCount(0);

    await admin.goto("/digest");
    const button = admin.getByRole("button", { name: /send test to me/i });
    const settings = await adminApi.json<{ send_test_available: boolean }>("GET", "/me/digest");
    if (!settings.send_test_available) {
      // No RESEND_API_KEY in this stack: the screen says so instead of letting the click 503.
      await expect(button).toBeDisabled();
      await expect(admin.getByText("Email sending is not set up in this deployment.")).toBeVisible();
      return;
    }
    await button.click();
    await expect(admin.getByText(/Sent at \d\d:\d\d|One test digest per hour/)).toBeVisible();
  });
});
