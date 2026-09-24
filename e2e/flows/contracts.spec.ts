import { test, expect } from "../fixtures";

test.describe("contracts", () => {
  test("seed contracts render CON-11 cap, confidentiality and missed notice", async ({
    buyer,
  }) => {
    await buyer.goto("/contracts");
    const contract = buyer.getByRole("row", { name: /CON-11/ });
    await expect(contract).toContainText(/cap.*3%/i);
    await expect(contract).toContainText(/expires in \d+d/i);
    await expect(contract).toContainText("sets do-not-cite on supplier");
    await expect(contract).toContainText(/notice window missed/i);
    await expect(
      buyer.getByRole("heading", { name: "Constraints in use" }),
    ).toBeVisible();
    await expect(buyer.getByText("Contract breach detector")).toBeVisible();
    await contract.getByRole("link", { name: "CON-11" }).click();
    await expect(
      buyer.getByRole("heading", { name: "Constraints in use" }),
    ).toBeVisible();
    await expect(buyer.getByText("CPI-linked, max 3%")).toBeVisible();
  });
});
