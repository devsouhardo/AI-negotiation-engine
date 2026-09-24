import type { Page } from "@playwright/test";

// /negotiations/:id (issue 261): the state stepper, draft with claim highlighting,
// firewall panel, and every state-transition action.
export class NegotiationPage {
  constructor(private readonly page: Page) {}

  state() {
    return this.page.getByTestId("state-current");
  }

  async setTarget(target: string, walkAway: string): Promise<void> {
    await this.page.getByLabel("Target price").fill(target);
    await this.page.getByLabel("Walk-away price").fill(walkAway);
    await this.page.getByRole("button", { name: /^set target$/i }).click();
  }

  async draftAsk(): Promise<void> {
    await this.page.getByRole("button", { name: /^draft ask$/i }).click();
  }

  async injectFabricatedNumber(): Promise<void> {
    await this.page.getByRole("button", { name: /fabricated number/i }).click();
  }

  claimBlocked() {
    return this.page.getByTestId("claim-blocked");
  }

  submitButton() {
    return this.page.getByRole("button", { name: /submit for approval/i });
  }

  async removeUnsourcedClaim(): Promise<void> {
    await this.page.getByRole("button", { name: /remove unsourced claim/i }).click();
  }

  async submitForApproval(): Promise<void> {
    await this.submitButton().click();
  }

  async approveAsAdmin(): Promise<void> {
    await this.page.getByRole("button", { name: /^approve$/i }).click();
  }

  async copyMailto(): Promise<void> {
    await this.page.getByRole("button", { name: /copy mailto/i }).click();
  }

  async markSent(): Promise<void> {
    await this.page.getByRole("button", { name: /mark sent/i }).click();
  }

  async reassess(): Promise<void> {
    await this.page.getByRole("button", { name: /^reassess$/i }).click();
  }

  async acceptCounter(): Promise<void> {
    await this.page.getByRole("button", { name: /accept counter/i }).click();
  }

  async closeAndRecord(): Promise<void> {
    await this.page.getByRole("button", { name: /close and record/i }).click();
  }

  // The workspace's own error line: an action the server refused (a policy violation, say).
  alert() {
    return this.page.getByRole("alert");
  }

  // One row of the evidence firewall table, by the claim's own text.
  firewallRow(claimText: string) {
    return this.page.getByTestId("firewall-table").getByRole("row").filter({ hasText: claimText });
  }

  // The approval decision control (DecisionButtons), shown while an approval is pending.
  approveButton() {
    return this.page.getByRole("button", { name: /^approve$/i });
  }

  async closeWithoutAgreement(): Promise<void> {
    await this.page.getByRole("button", { name: /close without agreement/i }).click();
  }
}
