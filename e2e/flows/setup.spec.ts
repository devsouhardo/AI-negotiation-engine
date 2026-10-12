import { test, expect } from "../fixtures";
import { env } from "../helpers/env";

test.describe("setup", () => {
  test("admin edits retention to 180 and sees Saved and the value after reload", async ({ admin, adminApi }) => {
    await admin.goto("/setup");

    const retentionInput = admin.getByRole("spinbutton", { name: "Keep data for" });
    await retentionInput.fill("180");

    await admin.getByRole("button", { name: "Save" }).click();

    await expect(admin.getByTestId("saved")).toBeVisible();

    await admin.reload();

    const reloadedInput = admin.getByRole("spinbutton", { name: "Keep data for" });
    await expect(reloadedInput).toHaveValue("180");

    // Restore to original value
    await adminApi.json("PUT", "/settings", { retention_days: 365 });
  });

  test("the data region is locked on the seeded tenant because documents exist", async ({ admin }) => {
    await admin.goto("/setup");

    await expect(admin.getByText("Locked: documents exist")).toBeVisible();
    await expect(admin.getByRole("button", { name: "EU", exact: true })).toHaveCount(0);
  });

  test("the autonomy level is shown read only and changed in Policy", async ({ admin, adminApi }) => {
    const { autonomy_level } = await adminApi.json<{ autonomy_level: number }>("GET", "/settings");
    await admin.goto("/setup");

    await expect(admin.getByText(new RegExp(`^Level ${autonomy_level.toString()}, `))).toBeVisible();
    await admin.getByRole("link", { name: "Change in Policy" }).click();
    await expect(admin).toHaveURL(/\/policy$/);
  });

  test("the side index reaches each section and the supplier email page", async ({ admin }) => {
    await admin.goto("/setup");
    const index = admin.getByRole("navigation", { name: "Setup sections" });
    // Sections grow when their data arrives; jump once they hold their final height.
    await expect(admin.getByText(/^\d+ of 10 done · none of these block work$/)).toBeVisible();

    await index.getByRole("link", { name: /^Onboarding/ }).click();
    await expect(admin).toHaveURL(/\/setup#onboarding$/);
    await expect(admin.getByRole("heading", { name: "Onboarding" })).toBeInViewport();
    await expect(admin.getByText(/^\d+ of 10 done · none of these block work$/)).toBeVisible();

    await index.getByRole("link", { name: "Supplier email" }).click();
    await expect(admin).toHaveURL(/\/setup\/email$/);
    await expect(admin.getByRole("heading", { level: 1, name: "Supplier email" })).toBeVisible();
  });

  test("inviting someone who is already a member says so under the field", async ({ admin, allow }) => {
    // Better Auth refuses the invitation with a 400; the screen shows why.
    allow(400, /\/api\/auth\/organization\/invite-member$/);
    await admin.goto("/setup");

    const form = admin.getByRole("form", { name: "Invite member" });
    await form.getByLabel("Email").fill(env.accounts.buyer?.email ?? "");
    await form.getByRole("button", { name: "Invite" }).click();
    await expect(form.getByRole("alert")).toHaveText("This person is already a member.");
  });
});
