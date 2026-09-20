import { test, expect } from "../fixtures";

test("seed list matches the real opportunity API and starting OPP-201 opens the workspace", async ({
  buyer,
  buyerApi,
}) => {
  const opportunities = await buyerApi.json<{
    items: Array<{ id: string; title: string; confidence: string }>;
  }>("GET", "/opportunities");
  const gloves = opportunities.items.find((item) =>
    /Nitrile gloves/i.test(item.title),
  );
  if (gloves === undefined)
    throw new Error("Seed gloves opportunity was not found");
  expect(gloves.confidence).toMatch(/verified|probable/);
  expect(opportunities.items.some((item) => /pallet/i.test(item.title))).toBe(
    false,
  );

  await buyer.goto(`/opportunities?id=${gloves.id}`);
  const row = buyer.getByRole("row", { name: /Nitrile gloves/i });
  await expect(row).toContainText(/Verified|Probable/);
  await expect(row).toContainText(/[1-9][\d,]*/);

  await expect(buyer.getByTestId("evidence-chain")).toContainText(
    /x [\d,]+ = [\d,.]+ USD\/yr/,
  );
  await buyer.getByRole("button", { name: "Start negotiation" }).click();
  await expect(buyer).toHaveURL(/\/negotiations\/[0-9a-f-]+$/);
});
