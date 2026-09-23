import type { Page } from "@playwright/test";

// /savings (issue 269): the four-stage bars and the events table.
export class SavingsPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/savings");
  }

  row(pattern: RegExp) {
    return this.page.getByRole("row", { name: pattern });
  }
}
