import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { OnboardingChecklist } from "./OnboardingChecklist";

describe("OnboardingChecklist", () => {
  it("lists done steps first and lets an admin mark a step done or pending", async () => {
    const onMark = vi.fn().mockResolvedValue(undefined);
    render(<OnboardingChecklist checklist={{ policy_limits_set: "done" }} canEdit onMark={onMark} />);

    const steps = screen.getAllByRole("listitem");
    expect(steps).toHaveLength(10);
    expect(steps[0]).toHaveTextContent("Policy limits set");
    expect(screen.queryByText(/M365|Microsoft/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Mark Mailbox connected done" }));
    await waitFor(() => {
      expect(onMark).toHaveBeenCalledWith("mailbox_connected", "done");
    });
    fireEvent.click(screen.getByRole("button", { name: "Mark Policy limits set pending" }));
    await waitFor(() => {
      expect(onMark).toHaveBeenCalledWith("policy_limits_set", "pending");
    });
  });

  it("links each pending step to the screen that does it", () => {
    render(<OnboardingChecklist checklist={{ contracts_uploaded: "done" }} canEdit onMark={vi.fn()} />);

    expect(screen.getByRole("link", { name: "Add documents" })).toHaveAttribute("href", "/documents/upload");
    expect(screen.getByRole("link", { name: "Import item list" })).toHaveAttribute("href", "/documents/upload");
    expect(screen.getByRole("link", { name: "Open suppliers" })).toHaveAttribute("href", "/suppliers");
    // A done step needs no way in.
    expect(screen.queryByRole("link", { name: "Upload contract" })).toBeNull();
  });

  it("offers no mark buttons to a reader", () => {
    render(<OnboardingChecklist checklist={{}} canEdit={false} onMark={vi.fn()} />);

    expect(screen.queryByRole("button")).toBeNull();
  });

  it("shows a failed mark", async () => {
    const onMark = vi.fn().mockRejectedValue(new Error("No answer from the server."));
    render(<OnboardingChecklist checklist={{}} canEdit onMark={onMark} />);

    fireEvent.click(screen.getByRole("button", { name: "Mark NetSuite sandbox done" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No answer from the server.");
  });
});
