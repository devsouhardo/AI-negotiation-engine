import { test, expect } from "../fixtures";

test.describe("setup", () => {
  test("admin edits retention to 180 and sees Saved and the value after reload", async ({ admin, adminApi }) => {
    await admin.goto("/setup");

    const retentionInput = admin.getByRole("spinbutton", { name: /retention days/i });
    await retentionInput.fill("180");

    await admin.getByRole("button", { name: "Save" }).click();

    await expect(admin.getByTestId("saved")).toBeVisible();

    await admin.reload();

    const reloadedInput = admin.getByRole("spinbutton", { name: /retention days/i });
    await expect(reloadedInput).toHaveValue("180");

    // Restore to original value
    await adminApi.json("PUT", "/settings", { retention_days: 365 });
  });

  test("region control is disabled on the seeded tenant because documents exist", async ({ admin }) => {
    await admin.goto("/setup");

    const usButton = admin.getByRole("group", { name: "Processing region" }).getByRole("button", { name: "US", exact: true });
    await expect(usButton).toBeDisabled();

    await expect(admin.getByText("pinned, documents exist")).toBeVisible();
  });
});
