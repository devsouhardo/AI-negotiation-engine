import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: the state machine end to end. Contract for issue 113; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("negotiation", () => {
  test.fixme(true, "implemented by issue 113");

  test("target outside policy is rejected with the violation", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/negotiations'); /* open NEG-0142 */ await buyer.getByRole('row',{name:/NEG-0142|Meridian/}).first().click(); await buyer.getByLabel(/target/i).fill('0.40'); await buyer.getByRole('button',{name:/set target/i}).click(); await expect(buyer.getByText(/concession_exceeds_limit/)).toBeVisible();
  });

  test("fabricated claim blocks submit and creates a review item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // as in the journey: draft, add the 0.61 sentence, expect claim-blocked, expect submit disabled, expect RV item in /review
  });

  test("do-not-cite off makes the Apex baseline claim allowed", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // toggle Apex as admin, recheck the draft, expect the 0.52 claim marked verified instead of excluded
  });

  test("buyer cannot approve a high-risk item", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/negotiations'); await buyer.getByRole('row',{name:/NEG-0131|Apex/}).first().click(); await expect(buyer.getByRole('button',{name:/^approve/i})).toHaveCount(0);
  });

  test("counter, reassess, accept counter, close won records agreed savings", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // as in the journey, on a fresh negotiation created from a seeded verified opportunity
  });

  test("close lost cancels the savings event", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    // create, target, draft, submit, approve, send, ingest reply_reject.eml, close without agreement, assert savings event cancelled via GET /savings/events
  });

});
