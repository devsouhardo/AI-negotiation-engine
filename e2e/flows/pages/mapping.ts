import type { Page } from "@playwright/test";

export type TaxConvention = "exclusive" | "inclusive" | "per_row";

// /documents/:id/map (issue 197): column targets, tax convention, start import.
export class MappingPage {
  constructor(private readonly page: Page) {}

  async mapColumn(target: string, sourceColumn: string): Promise<void> {
    await this.page.getByLabel(`Map ${target}`, { exact: true }).selectOption(sourceColumn);
  }

  async setMappingName(name: string): Promise<void> {
    await this.page.getByLabel("Mapping name").fill(name);
  }

  async chooseTaxConvention(convention: TaxConvention): Promise<void> {
    await this.page.getByRole("radio", { name: new RegExp(`^${convention.replace("_", " ")}\\b`, "i") }).check();
  }

  async startImport(): Promise<void> {
    const started = this.page.waitForResponse(
      (response) => response.url().endsWith("/imports") && response.request().method() === "POST",
    );
    const navigated = this.page.waitForURL(/\/documents\?highlight=/);
    await this.page.getByRole("button", { name: /^start import$/i }).click();
    const startedResponse = await started;
    await startedResponse.finished();
    await navigated;
  }
}
