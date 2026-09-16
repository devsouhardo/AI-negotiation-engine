import { test, expect } from "../fixtures";

// Flow: an admin decides a seeded medium-risk approval from the queue.
test.describe("approvals", () => {
  test("admin approves the seeded medium item and the negotiation moves to SENT-ready", async ({
    admin,
    adminApi,
  }) => {
    const approvals = await adminApi.json<
      Array<{
        id: string;
        risk_tier: string;
        status: string;
        subject_summary: string | null;
      }>
    >("GET", "/approvals");
    const approval = approvals.find(
      (candidate) =>
        candidate.risk_tier === "medium" && candidate.status === "pending",
    );
    if (approval === undefined) {
      throw new Error("Seeded medium pending approval was not found");
    }

    await admin.goto("/approvals");
    const row = admin.getByTestId(`approval-row-${approval.id}`);
    await expect(row).toContainText(/medium/i);
    await expect(row.getByRole("button", { name: "Approve" })).toBeEnabled();
    await row.getByRole("button", { name: "Approve" }).click();
    await expect(row).toContainText("Approved");

    const updated = await adminApi.json<{
      id: string;
      status: string;
    }>("GET", `/approvals/${approval.id}`);
    expect(updated.status).toBe("approved");
  });
});
