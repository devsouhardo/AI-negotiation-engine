import type { Page } from "@playwright/test";

// /review (issue 209): the review queue, resolving a pack.
export class ReviewPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/review");
  }

  // One queue row, matched by its accessible name (subject summary, reason, source, age).
  row(pattern: RegExp) {
    return this.page.getByRole("row", { name: pattern });
  }

  // A no-op when the pack was already resolved (e.g. a prior local run): resolving
  // removes the row from the queue for good, so a rerun against the same tenant
  // finds nothing left to confirm -- the resolved fact itself still stands. Waits
  // out the queue's own load first so "not found yet" is never mistaken for "gone".
  async resolvePack(rowPattern: RegExp, unitsPerPack: string): Promise<void> {
    // Only pack rows carry the field: item-match rows can also mention "case" (#738).
    const row = this.page
      .getByRole("row", { name: rowPattern })
      .filter({ has: this.page.getByLabel("Units per pack") })
      .first();
    const appeared = await row
      .waitFor({ state: "visible", timeout: 10_000 })
      .then(() => true)
      .catch(() => false);
    if (!appeared) return;
    await row.getByLabel("Units per pack").fill(unitsPerPack);
    await row.getByRole("button", { name: "Confirm pack" }).click();
  }
}
