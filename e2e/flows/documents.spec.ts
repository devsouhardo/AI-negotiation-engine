import { expect, test } from "../fixtures";

test.describe("documents", () => {
  test("lists seeded documents with filters and opens review from a quarantined row", async ({
    buyer,
  }) => {
    await buyer.goto("/documents");
    await expect(
      buyer.getByRole("heading", { name: "Documents" }),
    ).toBeVisible();
    await expect(buyer.getByTestId("documents-table")).toBeVisible();

    await buyer.getByLabel("Status filter").selectOption("quarantined");
    await expect(buyer).toHaveURL(/status=quarantined/);

    const quarantinedRow = buyer.getByTestId("document-row").first();
    await expect(quarantinedRow).toBeVisible();
    await quarantinedRow.getByRole("link", { name: "Review queue" }).click();
    await buyer.waitForURL(/\/review\?subject_type=document/);
    await expect(
      buyer.getByRole("heading", { name: "Review queue" }),
    ).toBeVisible();
  });
});
