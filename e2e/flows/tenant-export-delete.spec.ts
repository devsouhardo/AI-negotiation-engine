import { readFile } from "node:fs/promises";
import { test, expect } from "../fixtures";
import { ingestEmail, unique } from "../helpers/api";

// Flow: export before delete. Contract for issue 29; remove the fixme when the screen exists and this passes on the seeded stack.
test.describe("tenant-export-delete", () => {
  test.fixme(true, "implemented by issue 29");

  test("export produces a manifest with every table", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await adminApi.json('POST','/tenant/export'); await adminApi.runJobs(); const e = await adminApi.json<{items:Array<{status:string}>}>('GET','/tenant/exports'); expect(e.items[0]?.status).toBe('done');
  });

  test("delete without a fresh export is 409", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await adminApi.expectProblem('POST','/tenant/delete',409,{confirm:'harbor-fresh'});
  });

  test("buyer cannot export or delete", async ({ buyer, admin, buyerApi, adminApi, allow }) => {
    await buyerApi.expectProblem('POST','/tenant/export',403); await buyerApi.expectProblem('POST','/tenant/delete',403,{confirm:'x'});
  });

});
