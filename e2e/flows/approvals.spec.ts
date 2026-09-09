import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: tiers and roles. Contract for issue 114; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("approvals", () => {
  test.fixme(true, "implemented by issue 114");

  test("admin approves the medium item; the negotiation becomes send-ready", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/approvals'); await admin.getByRole('row',{name:/Meridian/}).getByRole('button',{name:/^approve$/i}).click(); await expect(admin.getByRole('row',{name:/Meridian/})).toContainText(/approved/i);
  });

  test("reject requires a note and returns the draft", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await admin.goto('/approvals'); await admin.getByRole('row',{name:/pending/i}).first().getByRole('button',{name:/reject/i}).click(); await expect(admin.getByRole('button',{name:/confirm reject/i})).toBeDisabled();
  });

  test("requester cannot approve their own high-risk item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // create a high-risk ask as admin, assert the approve button is disabled with the reason title
  });

});
