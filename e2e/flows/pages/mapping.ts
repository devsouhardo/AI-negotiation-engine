import type { Page } from "@playwright/test";

export type TaxConvention = "exclusive" | "inclusive" | "per_row";

// /documents/:id/map (issue 197): column targets, tax convention, start import.
export class MappingPage {
  constructor(private readonly page: Page) {}

  /** `field` is the field as the screen names it ("PO number"), the picker's label being "Map PO number". */
  async mapColumn(field: string, sourceColumn: string): Promise<void> {
    await this.page.getByLabel(`Map ${field}`, { exact: true }).selectOption(sourceColumn);
  }

  async setMappingName(name: string): Promise<void> {
    await this.page.getByLabel("Mapping name").fill(name);
  }

  async chooseTaxConvention(convention: TaxConvention): Promise<void> {
    // Each radio is a visually hidden input inside its chip ("Exclusive: Without tax"), so check
    // it without waiting for visibility; check() still asserts the radio ends up checked.
    await this.page
      .getByRole("radio", { name: new RegExp(`^${convention.replace("_", " ")}\\b`, "i") })
      .check({ force: true });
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
