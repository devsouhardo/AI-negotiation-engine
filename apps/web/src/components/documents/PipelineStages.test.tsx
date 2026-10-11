import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PipelineStages } from "./PipelineStages";

describe("PipelineStages", () => {
  it("renders stages given in JSONB key order in pipeline order", () => {
    render(
      <PipelineStages
        meta={{
          pipeline: {
            embed: { status: "done" },
            parse: { status: "done" },
            extract: { status: "review" },
            classify: { status: "done" },
            sender_check: { status: "done" },
          },
        }}
      />,
    );
    const group = screen.getByLabelText("Pipeline stages");
    const names = Array.from(group.children).map(
      (element) => element.textContent,
    );
    expect(names).toEqual([
      "Parse",
      "Sender Check",
      "Classify",
      "Embed",
      "Extract",
    ]);
    expect(within(group).getByText("Extract")).toHaveClass("text-need");
  });

  it("skips absent stages and gives review the needs-you colour", () => {
    render(
      <PipelineStages
        meta={{ pipeline: { extract: { status: "review" }, parse: "done" } }}
      />,
    );
    expect(screen.getByText("Extract")).toHaveClass("text-need");
    expect(screen.getByText("Parse")).toHaveClass("text-ok");
    expect(screen.queryByText("Embed")).toBeNull();
  });
});
