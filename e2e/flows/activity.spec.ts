import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: runs, audit and the tool matrix. Contract for issue 125; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("activity", () => {
  test.fixme(true, "implemented by issue 125");

  test("quarantined email run shows as blocked", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/activity'); await expect(buyer.getByRole('row',{name:/DOC-4402|quarantin/i})).toContainText(/blocked/i);
  });

  test("tool matrix marks create_po as never", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyer.goto('/activity?tab=tools'); await expect(buyer.getByRole('row',{name:/create_po/})).toContainText(/never/i);
  });

  test("audit deep link filters by entity", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    const n = await buyerApi.json<{items:Array<{id:string}>}>('GET','/negotiations'); await buyer.goto(`/activity?tab=audit&entity_type=negotiation&entity_id=${n.items[0]?.id}`); await expect(buyer.getByRole('row').first()).toContainText(/negotiation/);
  });

});
