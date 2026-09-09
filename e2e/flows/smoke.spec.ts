import { expect, test } from "@playwright/test"

test("home shows APRON", async ({ page }) => {
  await page.goto("/")
  await expect(page.getByRole("heading", { name: "APRON" })).toBeVisible()
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(0, 0, 0)")
})
