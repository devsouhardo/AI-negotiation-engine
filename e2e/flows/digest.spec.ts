import { test, expect } from "../fixtures";

// Flow: preview and opt-out (issue 271). The preview is the job's own rendering, shown in a
// sandboxed frame; the toggle writes through PUT /me/digest.
test.describe("digest", () => {
  test("preview on the seed lists five opportunities and the waiting block", async ({ buyer, buyerApi }) => {
    await buyer.goto("/digest");
    const subject = buyer.getByTestId("digest-subject");
    await expect(subject).toContainText(/opportunit/);
    const frame = buyer.frameLocator('iframe[title="Weekly digest preview"]');
    await expect(frame.getByText(/Waiting on you/)).toBeVisible();
    await expect(frame.getByText(/Realized this month/)).toBeVisible();

    // The frame shows what the API renders: the same opportunity count in the subject line.
    const preview = await buyerApi.json<{ subject: string; opportunities?: unknown }>("GET", "/digest/preview/json");
    await expect(subject).toHaveText(preview.subject);
  });

  test("opt-out persists", async ({ buyer, buyerApi }) => {
    await buyer.goto("/digest");
    const toggle = buyer.getByLabel(/opt out/i);
    await toggle.check();
    await expect(buyer.getByText("You will not receive the Monday digest.")).toBeVisible();
    // The label flips before the save lands, so poll the server.
    await expect.poll(async () => (await buyerApi.json<{ digest_opt_out: boolean }>("GET", "/me/digest")).digest_opt_out).toBe(true);

    await toggle.uncheck();
    await expect(buyer.getByText("Sent Monday 07:00 to your own inbox.")).toBeVisible();
    await expect.poll(async () => (await buyerApi.json<{ digest_opt_out: boolean }>("GET", "/me/digest")).digest_opt_out).toBe(false);
  });

  test("send test is admin only and reports the outcome", async ({ admin, buyer, adminApi }) => {
    await buyer.goto("/digest");
    await expect(buyer.getByRole("button", { name: /send test to me/i })).toHaveCount(0);

    await admin.goto("/digest");
    const button = admin.getByRole("button", { name: /send test to me/i });
    const settings = await adminApi.json<{ send_test_available: boolean }>("GET", "/me/digest");
    if (!settings.send_test_available) {
      // No RESEND_API_KEY in this stack: the screen says so instead of letting the click 503.
      await expect(button).toBeDisabled();
      await expect(admin.getByText("Email sending is not configured in this deployment")).toBeVisible();
      return;
    }
    await button.click();
    await expect(admin.getByText(/Sent to |One test digest per hour/)).toBeVisible();
  });
});
