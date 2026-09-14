import { describe, expect, it } from "vitest";
import { checklistStatus } from "./checklist";

describe("checklist", () => {
  it("region and retention set marks the row done", () => {
    const result = checklistStatus({
      region: "us",
      retention_days: 365,
    });

    const row = result.find((r) => r.key === "region_retention_decided");
    expect(row).toBeDefined();
    expect(row?.status).toBe("done");
  });

  it("rows without a data source are pending not blocking", () => {
    const result = checklistStatus({
      region: "us",
      retention_days: 365,
    });

    expect(result).toHaveLength(12);
    result.forEach((row) => {
      if (row.key !== "region_retention_decided") {
        expect(row.status).toBe("pending");
      }
    });
  });
});
