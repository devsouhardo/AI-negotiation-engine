import type { Page } from "@playwright/test";

// /opportunities (issue 246): the opportunity list and starting a negotiation from it.
export class OpportunitiesPage {
  constructor(private readonly page: Page) {}

  async goto(status: "open" | "all" = "open"): Promise<void> {
    await this.page.goto("/opportunities");
    if (status === "open") return;
    // A negotiation this same run already started (or closed) moves the
    // opportunity out of the default Open filter, so explicitly load all.
    const allStatusesLoaded = this.page.waitForResponse((response) => {
      const url = new URL(response.url());
      return (
        response.request().method() === "GET" &&
        url.pathname === "/opportunities" &&
        !url.searchParams.has("status")
      );
    });
    const [response] = await Promise.all([
      allStatusesLoaded,
      this.page.getByLabel("Status filter").selectOption({ label: "All statuses" }),
    ]);
    await response.finished();
  }

  row(pattern: RegExp) {
    return this.page.getByRole("row", { name: pattern });
  }

  async open(pattern: RegExp): Promise<void> {
    await this.row(pattern).click();
  }

  async startNegotiation(): Promise<void> {
    await this.page.getByRole("button", { name: /start negotiation/i }).click();
    await this.page.waitForURL(/\/negotiations\/[0-9a-f-]+$/);
  }
}
