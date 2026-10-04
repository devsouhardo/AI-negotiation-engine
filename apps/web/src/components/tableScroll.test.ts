import { describe, expect, it } from "vitest";

// At 390 px a table keeps its desktop columns and scrolls sideways inside its
// own container, never the page (#504). The container must be focusable and
// labelled so a keyboard can scroll it (axe scrollable-region-focusable).
const sources = import.meta.glob<string>(
  ["../components/**/*.tsx", "../routes/**/*.tsx", "!**/*.test.tsx"],
  { query: "?raw", import: "default", eager: true },
);

function tableContainers(): Array<{ where: string; opening: string }> {
  const found: Array<{ where: string; opening: string }> = [];
  for (const [file, source] of Object.entries(sources)) {
    let at = source.indexOf("<table");
    while (at !== -1) {
      const divAt = source.lastIndexOf("<div", at);
      const opening =
        divAt === -1 ? "" : source.slice(divAt, source.indexOf(">", divAt) + 1);
      const line = source.slice(0, at).split("\n").length;
      found.push({ where: `${file}:${String(line)}`, opening });
      at = source.indexOf("<table", at + 1);
    }
  }
  return found;
}

describe("table containers", () => {
  it("finds the app's tables", () => {
    expect(tableContainers().length).toBeGreaterThan(10);
  });

  it.each(tableContainers())(
    "$where scrolls inside a focusable, labelled container",
    ({ opening }) => {
      expect(opening).toContain("overflow-x-auto");
      expect(opening).toContain("tabIndex={0}");
      expect(opening).toMatch(/aria-label=("[^"]+"|\{)/);
    },
  );
});
