import path from "node:path";

import { test, expect } from "../fixtures";
import { unique } from "../helpers/api";

const fixturePath = path.resolve(
  import.meta.dirname,
  "fixtures",
  "netsuite_po_export.csv",
);

test.describe("document mapping", () => {
  test("maps the NetSuite export and starts an import", async ({
    buyer,
    adminApi,
    buyerApi,
  }) => {
    const mappingName = unique("e2e-po-mapping");
    await adminApi.json("POST", "/import-mappings", {
      name: mappingName,
      template: "po",
      column_map: {
        po_number: "PO Number",
        ordered_at: "Date",
        supplier_name: "Vendor",
        description: "Description",
        quantity: "Qty",
        unit_price: "Rate",
        currency: "Currency",
      },
      tax_convention: "exclusive",
    });

    await buyer.goto("/documents");
    await buyer.getByTestId("upload").setInputFiles(fixturePath);
    await buyer.waitForURL(/\/documents\/[^/]+\/map/);

    await expect(
      buyer.getByRole("button", { name: /start import/i }),
    ).toBeDisabled();
    await buyer.getByLabel("Saved mapping").selectOption({ label: mappingName });
    await buyer.getByRole("radio", { name: /exclusive/i }).check();

    const importResponse = buyer.waitForResponse(
      (response) =>
        response.url().endsWith("/imports") &&
        response.request().method() === "POST" &&
        response.status() === 202,
    );
    await buyer.getByRole("button", { name: /start import/i }).click();
    const importRun = (await (await importResponse).json()) as {
      document_id?: unknown;
      mapping_id?: unknown;
      status?: unknown;
    };
    expect(typeof importRun.document_id).toBe("string");
    expect(typeof importRun.mapping_id).toBe("string");
    expect(["queued", "running"]).toContain(importRun.status);

    await buyerApi.runJobs();
  });
});
