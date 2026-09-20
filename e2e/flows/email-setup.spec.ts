import { test, expect } from "../fixtures";

test.describe("email-setup", () => {
  test("shows the seeded tenant forwarding address and mailbox status", async ({ admin }) => {
    await admin.goto("/setup/email");
    await expect(admin.getByTestId("ingest-address")).toContainText("@");
    await expect(admin.getByText(/Gmail/)).toContainText(/pending/i);
  });
});
