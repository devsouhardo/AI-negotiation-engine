import { describe, expect, it } from "vitest";
import { CHECKLIST_ROWS, checklistStatus } from "./checklist";

describe("checklist", () => {
  it("renders the stored status, not a status derived from other settings", () => {
    const result = checklistStatus({ region_retention_decided: "pending", nda_dpa_signed: "done" });

    expect(result.find((r) => r.key === "region_retention_decided")?.status).toBe("pending");
    expect(result.find((r) => r.key === "nda_dpa_signed")?.status).toBe("done");
  });

  it("lists the API's ten items with mailbox connected and no Microsoft rows", () => {
    const result = checklistStatus({});

    expect(result).toHaveLength(10);
    expect(result.map((r) => r.key)).toContain("mailbox_connected");
    expect(CHECKLIST_ROWS.some((r) => /M365|Microsoft/.test(r.label))).toBe(false);
    result.forEach((row) => {
      expect(row.status).toBe("pending");
    });
  });
});
