import type { Page } from "@playwright/test";

// /review is Check (issue 775): a list of open questions and the selected one's detail.
export class ReviewPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/review");
  }

  // One question in the list, matched by its text (the question and its subject).
  row(pattern: RegExp) {
    return this.page.getByTestId(/^review-row-/).filter({ hasText: pattern });
  }

  // The selected question: why APRON stopped, the evidence and the answers.
  detail() {
    return this.page.getByTestId("review-detail");
  }

  // Confirms the first open pack question whose detail matches `pattern`. A no-op when
  // none is left (e.g. a prior local run resolved it): resolving removes the question for
  // good, and the resolved fact still stands. Waits out the list's load first so "not
  // found yet" is never mistaken for "gone".
  async resolvePack(pattern: RegExp, unitsPerPack: string): Promise<void> {
    const rows = this.page.getByTestId(/^review-row-/);
    const appeared = await rows
      .first()
      .waitFor({ state: "visible", timeout: 10_000 })
      .then(() => true)
      .catch(() => false);
    if (!appeared) return;
    const detail = this.detail();
    for (let index = 0; index < (await rows.count()); index += 1) {
      const row = rows.nth(index);
      const id = (await row.getAttribute("data-testid"))?.replace("review-row-", "") ?? "";
      await row.click();
      // Selecting puts the item's id in the URL; the detail then shows that item.
      await this.page.waitForURL(new RegExp(`[?&]id=${id}`));
      await detail.waitFor();
      // Only pack questions carry the field: item-match questions can also mention "case" (#738).
      const units = detail.getByLabel("Units per pack");
      if ((await units.count()) === 0 || !pattern.test((await detail.textContent()) ?? "")) continue;
      await units.fill(unitsPerPack);
      await detail.getByRole("button", { name: /^Confirm pack/ }).click();
      return;
    }
  }
}
