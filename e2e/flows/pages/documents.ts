import type { Page } from "@playwright/test";

// /documents (issue 197): upload panel, document rows, per-run import progress.
export class DocumentsPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    const importsLoaded = this.page.waitForResponse((response) => {
      const url = new URL(response.url());
      return response.request().method() === "GET" && url.pathname === "/imports";
    });
    await this.page.goto("/documents");
    const response = await importsLoaded;
    await response.finished();
  }

  // Returns the created document's id: uploading the same-named fixture on a rerun
  // (local iteration, never reset between runs) can otherwise leave more than one
  // row matching the same filename, so callers key back on this id, not the name.
  async upload(filePath: string): Promise<string> {
    await this.page.getByRole("button", { name: /upload document/i }).click();
    const finalized = this.page.waitForResponse(
      (response) =>
        response.url().endsWith("/documents") &&
        response.request().method() === "POST" &&
        response.status() < 300,
    );
    await this.page.getByLabel("Upload file").setInputFiles(filePath);
    const response = await finalized;
    const body = (await response.json()) as { id: string };
    return body.id;
  }

  row(pattern: RegExp) {
    return this.page.getByRole("row", { name: pattern });
  }

  rowById(documentId: string) {
    // The full id, not its 8-character prefix, which UUIDv7 rows made together share (#621).
    return this.page.locator(`[data-testid="document-row"][data-document-id="${documentId}"]`);
  }

  async waitForMapRedirect(): Promise<void> {
    await this.page.waitForURL(/\/documents\/.*\/map/);
  }
}
