import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: preview and opt-out. Contract for issue 123; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("digest", () => {
  test.fixme(true, "implemented by issue 123");

  test("preview lists five opportunities and the waiting block", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/digest'); const frame = buyer.frameLocator('iframe'); await expect(frame.getByText(/5 opportunities/)).toBeVisible(); await expect(frame.getByText(/Waiting on you/)).toBeVisible();
  });

  test("opt-out persists", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/digest'); await buyer.getByLabel(/opt out/i).check(); const me = await buyerApi.json<{digest_opt_out:boolean}>('GET','/me/digest'); expect(me.digest_opt_out).toBe(true);
  });

});
