import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";

import { OnboardingChecklist } from "./OnboardingChecklist";

describe("OnboardingChecklist", () => {
  it("shows the stored status and lets an admin mark an item done", async () => {
    const onMark = vi.fn().mockResolvedValue(undefined);
    render(<OnboardingChecklist checklist={{ nda_dpa_signed: "done" }} canEdit onMark={onMark} />);

    expect(screen.getByText(/Region \+ retention decided/).textContent).toContain("pending");
    expect(screen.getByText(/Mailbox connected/)).toBeInTheDocument();
    expect(screen.queryByText(/M365|Microsoft/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Mark Mailbox connected done" }));
    await waitFor(() => {
      expect(onMark).toHaveBeenCalledWith("mailbox_connected", "done");
    });
    expect(screen.getByRole("button", { name: "Mark NDA / DPA signed pending" })).toBeInTheDocument();
  });

  it("offers no mark buttons to a reader", () => {
    render(<OnboardingChecklist checklist={{}} canEdit={false} onMark={vi.fn()} />);

    expect(screen.queryByRole("button")).toBeNull();
  });
});
