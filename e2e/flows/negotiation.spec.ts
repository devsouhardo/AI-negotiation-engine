import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";
import path from "node:path";

// Flow: the state machine end to end. Contract for issue 113 (now shipped as #261); the walk below is
// implemented and passing. The remaining scenarios in this file are each their own future issue's
// contract (do-not-cite toggling, a second review-queue round trip, a lost close) and stay test.fixme
// until that issue's backend and fixtures exist -- #261's own scope is the screen and the one named walk.
test.describe("negotiation", () => {
  test("walks NEG-0142 from target to closed on the seed", async ({ buyer, admin, buyerApi, allow }) => {
    // The mock's NEG-0142 is a UUID-keyed row on the real seed, not a literal
    // ID: it is the negotiation created from the seed's verified Meridian
    // gloves opportunity, walked the same way the product-mock demo does
    // ("target -> draft -> approve -> reply -> close -> invoice").
    let negotiationUrl = "";

    await test.step("start the negotiation from the seeded Meridian gloves opportunity", async () => {
      await buyer.goto("/opportunities");
      await buyer.getByRole("row", { name: /Meridian Supplies/i }).first().click();
      await buyer.getByRole("button", { name: /start negotiation/i }).click();
      await buyer.waitForURL(/\/negotiations\//);
      negotiationUrl = buyer.url();
      await expect(buyer.getByTestId("state-current")).toHaveText("INITIATED");
    });

    await test.step("set target and draft the ask", async () => {
      await buyer.getByLabel(/target price/i).fill("0.455");
      await buyer.getByLabel(/walk-away price/i).fill("0.475");
      await buyer.getByRole("button", { name: /^set target$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("TARGET_SET");
      await buyer.getByRole("button", { name: /^draft ask$/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("ASK_DRAFTED");
    });

    await test.step("a fabricated number blocks submit until removed", async () => {
      await buyer.getByRole("button", { name: /fabricated number/i }).click();
      await expect(buyer.getByTestId("claim-blocked")).toBeVisible();
      await expect(buyer.getByRole("button", { name: /submit for approval/i })).toBeDisabled();
      await buyer.getByRole("button", { name: /remove unsourced claim/i }).click();
      await expect(buyer.getByTestId("claim-blocked")).toHaveCount(0);
    });

    await test.step("submit for approval", async () => {
      await buyer.getByRole("button", { name: /submit for approval/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("WAITING_APPROVAL");
    });

    await test.step("admin approves, buyer sends the mailto draft", async () => {
      await admin.goto(negotiationUrl);
      await admin.getByRole("button", { name: /^approve$/i }).click();
      await buyer.goto(negotiationUrl);
      await buyer.getByRole("button", { name: /copy mailto/i }).click();
      await buyer.getByRole("button", { name: /mark sent/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("SENT");
    });

    await test.step("supplier counters, buyer accepts the written counter, then closes", async () => {
      const raw = await readFile(
        path.resolve(import.meta.dirname, "..", "fixtures", "files", "reply_counter_0468.eml"),
      );
      const res = await ingestEmail(
        Buffer.from(raw.toString("utf8").replace("{{MESSAGE_ID}}", unique("reply"))),
      );
      expect(res.status).toBe(201);
      await expect(async () => {
        await buyer.reload();
        await expect(buyer.getByTestId("state-current")).toHaveText("COUNTER");
      }).toPass({ timeout: 60_000, intervals: [2_000] });
      await buyer.getByRole("button", { name: /accept counter/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("ACCEPT");
      await buyer.getByRole("button", { name: /close and record/i }).click();
      await expect(buyer.getByTestId("state-current")).toHaveText("CLOSED");
    });
  });

  test("target outside policy is rejected with the violation", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "own contract: a second seeded negotiation for a policy-violation walk");
  });

  test("fabricated claim blocks submit and creates a review item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "own contract: asserts the review queue side effect, not just the workspace");
  });

  test("do-not-cite off makes the Apex baseline claim allowed", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "own contract: needs the do-not-cite toggle flow from the suppliers screen");
  });

  test("buyer cannot approve a high-risk item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "own contract: needs a seeded high-risk negotiation");
  });

  test("close lost cancels the savings event", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    test.fixme(true, "own contract: asserts the savings screen's cancelled state");
  });
});
