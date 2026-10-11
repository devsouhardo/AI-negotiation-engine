import { describe, expect, it } from "vitest";

import { baselineText, documentKindText, reasonText, sourceText, unresolvedText } from "./reasonCodes";

describe("reason codes read as words", () => {
  it("maps known codes and never shows an unknown raw code", () => {
    expect(unresolvedText("pack_unconfirmed")).toBe("The pack size is not confirmed.");
    expect(unresolvedText("something_new")).toBe("Not comparable yet.");
    expect(baselineText("outside_window")).toBe("The last comparable price is older than six months.");
    expect(baselineText("baseline observation not found")).toBe("No baseline price yet.");
    expect(baselineText(null)).toBe("No baseline price yet.");
    expect(reasonText("made_up_code")).toBe("Blocked by policy.");
  });

  it("names sources and document kinds", () => {
    expect(sourceText("po")).toBe("Purchase order");
    expect(sourceText("csv")).toBe("Spreadsheet");
    expect(documentKindText("item_list")).toBe("Item list");
    expect(documentKindText("weird_kind")).toBe("Document");
  });
});
