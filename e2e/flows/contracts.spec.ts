import { test, expect } from "../fixtures";
import type { Page } from "@playwright/test";

const contractFixture = new URL(
  "../fixtures/files/contract_apex.pdf",
  import.meta.url,
).pathname;

type Contract = {
  id: string;
  document_id: string | null;
  supplier_id: string;
  constraints: Array<{
    kind: string;
    clause_text: string;
    page: number | null;
  }>;
};

class ContractsPage {
  constructor(private readonly page: Page) {}

  async goto(): Promise<void> {
    await this.page.goto("/contracts");
  }

  async uploadContract(
    filePath: string,
    supplierName: string,
  ): Promise<{ documentId: string; kind: unknown; supplierId: unknown }> {
    await this.page.getByRole("button", { name: "Upload contract" }).click();
    const fileInput = this.page.getByLabel("Upload file");
    await expect(fileInput).toBeDisabled();
    await this.page
      .getByLabel("Supplier")
      .selectOption({ label: supplierName });
    await expect(fileInput).toBeEnabled();
    const finalized = this.page.waitForResponse(
      (response) =>
        response.url().endsWith("/documents") &&
        response.request().method() === "POST" &&
        response.status() < 300,
    );
    const finalizeRequest = this.page.waitForRequest(
      (request) =>
        request.url().endsWith("/documents") &&
        request.method() === "POST",
    );
    await fileInput.setInputFiles(filePath);

    const request = await finalizeRequest;
    const response = await finalized;
    const body = (await response.json()) as { id?: unknown };
    if (typeof body.id !== "string") {
      throw new Error("Upload response has no document id");
    }
    const payload = request.postDataJSON() as {
      kind?: unknown;
      supplier_id?: unknown;
    };
    return {
      documentId: body.id,
      kind: payload.kind,
      supplierId: payload.supplier_id,
    };
  }

  async openContract(contractId: string): Promise<void> {
    await this.page.reload();
    const link = this.page.locator(`a[href="/contracts/${contractId}"]`);
    await expect(link).toBeVisible();
    await link.click();
  }
}

test.describe("contracts", () => {
  test("seed contracts render CON-11 cap, confidentiality and missed notice", async ({
    buyer,
  }) => {
    await buyer.goto("/contracts");
    const contract = buyer.getByRole("row", { name: /CON-11/ });
    await expect(contract).toContainText(/cap.*3%/i);
    await expect(contract).toContainText(/expires in \d+d/i);
    await expect(contract).toContainText("sets do-not-cite on supplier");
    await expect(contract).toContainText(/notice window missed/i);
    await expect(
      buyer.getByRole("heading", { name: "Constraints in use" }),
    ).toBeVisible();
    await expect(buyer.getByText("Contract breach detector")).toBeVisible();
    await contract.getByRole("link", { name: "CON-11" }).click();
    await expect(
      buyer.getByRole("heading", { name: "Constraints in use" }),
    ).toBeVisible();
    await expect(buyer.getByText("CPI-linked, max 3%")).toBeVisible();
  });

  test("upload creates constraints with clause evidence", async ({
    buyer,
    buyerApi,
  }) => {
    // Draining classify -> embed -> extract_document -> extract_contract
    // synchronously means four real Gemini calls in one request; the default
    // 60s test timeout doesn't fit that chain.
    test.setTimeout(120_000);
    const contracts = new ContractsPage(buyer);
    await contracts.goto();
    const upload = await contracts.uploadContract(
      contractFixture,
      "Apex Packaging Co",
    );
    expect(upload.kind).toBe("contract");
    expect(typeof upload.supplierId).toBe("string");

    await buyerApi.runJobs();
    let contract: Contract | undefined;
    await expect
      .poll(
        async () => {
          const result = await buyerApi.json<{ items: Contract[] }>(
            "GET",
            "/contracts?limit=200&offset=0",
          );
          contract = result.items.find(
            (item) => item.document_id === upload.documentId,
          );
          return (
            contract?.constraints.some(
              ({ kind }) => kind === "price_adjustment",
            ) ?? false
          );
        },
        { timeout: 45_000, intervals: [250, 500, 1_000, 2_000] },
      )
      .toBe(true);
    if (contract === undefined) {
      throw new Error("Uploaded contract was not created by extraction");
    }
    expect(contract.supplier_id).toBe(upload.supplierId);

    await contracts.openContract(contract.id);
    const adjustment = buyer
      .locator("li")
      .filter({ hasText: /price adjustment/i });
    await expect(adjustment).toContainText(
      "Annual price adjustments are capped at 3 percent and tied to CPI.",
    );
    await expect(adjustment).toContainText(/page \d+/i);
    await expect(
      adjustment.getByRole("link", { name: "Open document" }),
    ).toHaveAttribute("href", `/documents?highlight=${upload.documentId}`);

    const paymentTerms = buyer
      .locator("li")
      .filter({ hasText: /payment terms/i });
    await expect(paymentTerms).toContainText("Invoices are payable Net 45.");
  });
});
