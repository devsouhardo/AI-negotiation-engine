import type { Page } from "@playwright/test";

// /savings (issue 269, #793): the four stages side by side and the savings-by-item table.
export class SavingsPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/savings");
  }

  row(pattern: RegExp) {
    return this.page.getByRole("row", { name: pattern });
  }
}
