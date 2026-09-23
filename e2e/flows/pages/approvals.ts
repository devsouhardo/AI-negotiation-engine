import type { Page } from "@playwright/test";

// /approvals (issue 262): the queue, one row per pending decision.
export class ApprovalsPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/approvals");
  }

  row(approvalId: string) {
    return this.page.getByTestId(`approval-row-${approvalId}`);
  }

  async approve(approvalId: string): Promise<void> {
    await this.row(approvalId).getByRole("button", { name: "Approve" }).click();
  }
}
