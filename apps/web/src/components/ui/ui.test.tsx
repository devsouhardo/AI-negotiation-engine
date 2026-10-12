import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FilterTabs } from "./FilterTabs";
import { ListDetail } from "./ListDetail";
import { ErrorState, EmptyState, SkeletonRows } from "./states";
import { ProgressBar, StatusDot, StepTrack } from "./status";
import { StepTimeline, formatDuration } from "./StepTimeline";

afterEach(() => {
  vi.useRealTimers();
});

describe("formatDuration", () => {
  it("reads seconds, then minutes, then hours", () => {
    expect(formatDuration(3_400)).toBe("3 s");
    expect(formatDuration(41_000)).toBe("41 s");
    expect(formatDuration(61_000)).toBe("1:01");
    expect(formatDuration(362_000)).toBe("6:02");
    expect(formatDuration(3_849_000)).toBe("1:04:09");
    expect(formatDuration(-5)).toBe("0 s");
  });
});

describe("StepTimeline", () => {
  const steps = [
    { key: "parse", label: "Read text", state: "done" as const, startedAt: "2026-10-11T10:02:12Z", finishedAt: "2026-10-11T10:02:15Z" },
    { key: "extract", label: "Reading prices", state: "current" as const, startedAt: "2026-10-11T10:02:18Z" },
    { key: "compare", label: "Compare", state: "todo" as const },
  ];

  it("shows each step's clock time and duration, and ticks the running one", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-10-11T10:02:59Z"));
    render(<StepTimeline steps={steps} timezone="UTC" label="Pipeline" />);

    const items = screen.getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("10:02:12");
    expect(items[0]).toHaveTextContent("3 s");
    expect(items[1]).toHaveTextContent("41 s");
    expect(items[2]).toHaveTextContent("next");

    act(() => {
      vi.advanceTimersByTime(20_000);
    });
    expect(items[1]).toHaveTextContent("1:01");
  });
});

describe("status pieces", () => {
  it("ProgressBar exposes its value and fills to it", () => {
    render(<ProgressBar value={62} max={100} label="Upload progress" />);
    const bar = screen.getByRole("progressbar", { name: "Upload progress" });
    expect(bar).toHaveAttribute("aria-valuenow", "62");
    expect(bar.firstElementChild).toHaveStyle({ width: "62%" });
  });

  it("StatusDot carries its tone and label", () => {
    render(<StatusDot tone="work">Reading prices</StatusDot>);
    expect(screen.getByText("Reading prices")).toHaveAttribute("data-tone", "work");
  });

  it("StepTrack renders one segment per step", () => {
    render(<StepTrack steps={["done", "done", "current", "todo"]} label="Step 3 of 4" />);
    const track = screen.getByRole("img", { name: "Step 3 of 4" });
    expect(Array.from(track.children).map((segment) => segment.getAttribute("data-state"))).toEqual([
      "done",
      "done",
      "current",
      "todo",
    ]);
  });
});

describe("states", () => {
  it("SkeletonRows announces loading once", () => {
    render(<SkeletonRows label="Loading documents" rows={3} />);
    expect(screen.getByRole("status", { name: "Loading documents" })).toBeInTheDocument();
  });

  it("EmptyState says why and offers the next step", () => {
    render(<EmptyState title="No opportunities yet." reason="They appear when two suppliers quote one item." actions={<button type="button">Add a quote</button>} />);
    expect(screen.getByText("No opportunities yet.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a quote" })).toBeInTheDocument();
  });

  it("ErrorState retries and says when older data stays on screen", () => {
    const retry = vi.fn();
    render(<ErrorState message="Couldn't refresh documents." onRetry={retry} stale />);
    expect(screen.getByRole("alert")).toHaveTextContent("Showing what loaded before.");
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(retry).toHaveBeenCalledOnce();
  });
});

describe("FilterTabs", () => {
  it("presses the active tab, colors only a non-zero toned count, and reports undefined for All", () => {
    const onChange = vi.fn();
    render(
      <FilterTabs
        tabs={[
          { id: undefined, label: "All", count: 20 },
          { id: "not_cited", label: "Not cited", count: 16 },
          { id: "below", label: "Below minimum", count: 1, tone: "need" },
        ]}
        active="not_cited"
        onChange={onChange}
      />,
    );
    expect(screen.getByRole("button", { name: "Not cited 16" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText("1")).toHaveClass("text-need");
    expect(screen.getByText("20")).toHaveClass("text-dim");
    fireEvent.click(screen.getByRole("button", { name: "All 20" }));
    expect(onChange).toHaveBeenCalledWith(undefined);
  });
});

describe("ListDetail", () => {
  it("shows the placeholder until a record is selected, then the record with a phone back button", () => {
    const onBack = vi.fn();
    const { rerender } = render(
      <ListDetail list={<p>rows</p>} detail={null} placeholder="Pick a supplier." backLabel="Suppliers" onBack={onBack} />,
    );
    expect(screen.getByText("Pick a supplier.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Suppliers/ })).toBeNull();

    rerender(
      <ListDetail list={<p>rows</p>} detail={<p>Apex</p>} placeholder="Pick a supplier." backLabel="Suppliers" onBack={onBack} />,
    );
    expect(screen.getByText("Apex")).toBeInTheDocument();
    expect(screen.getByText("rows").parentElement).toHaveClass("hidden");
    fireEvent.click(screen.getByRole("button", { name: "‹ Suppliers" }));
    expect(onBack).toHaveBeenCalled();
  });
});
