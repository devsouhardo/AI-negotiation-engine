import type { Page } from "@playwright/test";

// /negotiations/:id (issues 261, 777): the six-step strip, the draft as an email with claim marks,
// its sources and policy checks, the approval in place, and every state-transition action.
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
    await this.page.getByRole("button", { name: /^open in mail app$/i }).click();
  }

  async markSent(): Promise<void> {
    await this.page.getByRole("button", { name: /^i sent it$/i }).click();
  }

  async reassess(): Promise<void> {
    await this.page.getByRole("button", { name: /^ask again$/i }).click();
  }

  // "Accept 0.468, needs approval": it asks for an approval; nothing is agreed until it is decided (#785).
  async acceptCounter(): Promise<void> {
    await this.page.getByRole("button", { name: /^accept /i }).click();
  }

  // The line under the counter while its accept waits on an approval.
  acceptPending() {
    return this.page.getByText(/waits on (you|an approver)\.$/);
  }

  // "Not a counter?": reads the counter again as the buyer says it is.
  async reclassifyCounter(kind: "Accept" | "Decline" | "Counter"): Promise<void> {
    await this.page.getByRole("button", { name: "Not a counter?" }).click();
    const form = this.page.getByRole("form", { name: /classify reply/i });
    await form.getByRole("radio", { name: kind === "Decline" ? "Reject" : kind }).check();
    await form.getByRole("button", { name: /classify reply/i }).click();
  }

  // Edit target in the approval bar (#799): reopens the target step with the current prices filled in.
  async editTarget(target: string): Promise<void> {
    await this.page.getByRole("button", { name: /^edit target$/i }).click();
    await this.page.getByLabel("Target price").fill(target);
    await this.page.getByRole("button", { name: /^save target$/i }).click();
  }

  async closeAndRecord(): Promise<void> {
    await this.page.getByRole("button", { name: /^close as won$/i }).click();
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
    await this.page.getByRole("button", { name: /^close as lost$/i }).click();
  }
}
