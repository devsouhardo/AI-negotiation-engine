import type { Page } from "@playwright/test";

// /compare (issue 234): the comparison table, pack confirmation, the best row.
export class ComparePage {
  constructor(private readonly page: Page) {}

  async gotoRfq(rfqId: string): Promise<void> {
    await this.page.goto(`/compare?rfqId=${rfqId}`);
  }

  table() {
    return this.page.getByTestId("compare-table");
  }

  row(pattern: RegExp) {
    return this.table().getByRole("row", { name: pattern });
  }

  // A no-op when already confirmed (a prior local run, or the review queue already
  // confirmed the same underlying pack fact): the checkbox for an already-confirmed
  // pack is gone from this screen, not merely checked.
  async confirmPack(labelPattern: RegExp): Promise<void> {
    const checkbox = this.page.getByLabel(labelPattern);
    const appeared = await checkbox
      .waitFor({ state: "visible", timeout: 10_000 })
      .then(() => true)
      .catch(() => false);
    if (!appeared || (await checkbox.isChecked())) return;
    const confirmed = this.page.waitForResponse(
      (response) => /\/packs\/.*\/confirm$/.test(response.url()) && response.request().method() === "POST",
    );
    await checkbox.check();
    await confirmed;
  }

  bestRow() {
    return this.page.getByTestId("best-row");
  }
}
