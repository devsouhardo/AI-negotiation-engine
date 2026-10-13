import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PeoplePanel, type PeopleActions } from "./PeoplePanel";

const members = [
  { id: "m-owner", role: "owner", userId: "u-owner", user: { name: "Olivia Owner", email: "owner@b.test" } },
  { id: "m-self", role: "admin", userId: "u-self", user: { name: "Signed In", email: "self@b.test" } },
  { id: "m-buyer", role: "member", userId: "u-buyer", user: { name: "Bea Buyer", email: "buyer@b.test" } },
];

const invitations = [
  { id: "i-pending", email: "pending@b.test", role: "member", status: "pending", expiresAt: "2026-10-17T12:00:00Z" },
  { id: "i-accepted", email: "accepted@b.test", role: "member", status: "accepted", expiresAt: "2026-10-17T12:00:00Z" },
  { id: "i-canceled", email: "canceled@b.test", role: "admin", status: "canceled", expiresAt: "2026-10-17T12:00:00Z" },
];

function noopActions(): PeopleActions {
  return { invite: vi.fn(async () => {}), cancel: vi.fn(async () => {}), changeRole: vi.fn(async () => {}), remove: vi.fn(async () => {}) };
}

function renderPanel(overrides?: Partial<Parameters<typeof PeoplePanel>[0]>) {
  const actions = overrides?.actions ?? noopActions();
  render(
    <PeoplePanel
      members={members}
      invitations={invitations}
      currentUserId="u-self"
      canManage
      {...overrides}
      actions={actions}
    />,
  );
  return actions;
}

describe("PeoplePanel", () => {
  it("lists each member with email and role, and marks the signed-in one", () => {
    renderPanel();
    const self = screen.getByTestId("member-row-m-self");
    expect(self).toHaveTextContent("Signed In");
    expect(self).toHaveTextContent("self@b.test");
    expect(self).toHaveTextContent("Admin");
    expect(self).toHaveTextContent("you");
    expect(screen.getByTestId("member-row-m-owner")).toHaveTextContent("Owner");
    expect(screen.getByTestId("member-row-m-buyer")).toHaveTextContent("Buyer");
  });

  it("admin sees the invite row", () => {
    renderPanel();
    expect(screen.getByRole("form", { name: "Invite member" })).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("placeholder", "name@b.test");
    expect(screen.getByRole("button", { name: "Invite" })).toBeInTheDocument();
  });

  it("buyer does not see the invite row or any management action", () => {
    renderPanel({ canManage: false });
    expect(screen.queryByRole("form", { name: "Invite member" })).not.toBeInTheDocument();
    for (const name of ["Invite", "Make admin", "Make buyer", "Remove", "Resend", "Cancel"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("lists only pending invitations, with when they expire", () => {
    renderPanel();
    const row = screen.getByTestId("invitation-row-i-pending");
    expect(row).toHaveTextContent("Invited");
    expect(row).toHaveTextContent("pending@b.test");
    expect(row).toHaveTextContent(/expires Oct 1[78]/);
    expect(screen.queryByText(/accepted@b\.test/)).not.toBeInTheDocument();
    expect(screen.queryByText(/canceled@b\.test/)).not.toBeInTheDocument();
  });

  it("invite sends the email and the chosen role", async () => {
    const actions = renderPanel();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@b.test" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "admin" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    await waitFor(() => {
      expect(actions.invite).toHaveBeenCalledWith("new@b.test", "admin");
    });
  });

  it("a role change is one click", async () => {
    const actions = renderPanel();
    fireEvent.click(within(screen.getByTestId("member-row-m-buyer"), "Make admin"));
    await waitFor(() => {
      expect(actions.changeRole).toHaveBeenCalledWith("m-buyer", "admin");
    });
  });

  it("remove asks first in place, and Keep does nothing", async () => {
    const actions = renderPanel();
    const row = screen.getByTestId("member-row-m-buyer");
    fireEvent.click(within(row, "Remove"));
    expect(row).toHaveTextContent("Remove? They lose access now.");
    expect(actions.remove).not.toHaveBeenCalled();

    fireEvent.click(within(row, "Keep"));
    expect(row).not.toHaveTextContent("Remove?");
    expect(actions.remove).not.toHaveBeenCalled();

    fireEvent.click(within(row, "Remove"));
    fireEvent.click(within(row, "Remove"));
    await waitFor(() => {
      expect(actions.remove).toHaveBeenCalledWith("m-buyer");
    });
  });

  it("owner and the signed-in user have no role or remove actions", () => {
    renderPanel();
    for (const id of ["m-owner", "m-self"]) {
      expect(screen.getByTestId(`member-row-${id}`).querySelector("button")).toBeNull();
    }
  });

  it("resend and cancel a pending invitation", async () => {
    const actions = renderPanel();
    const row = screen.getByTestId("invitation-row-i-pending");
    fireEvent.click(within(row, "Resend"));
    await waitFor(() => {
      expect(actions.invite).toHaveBeenCalledWith("pending@b.test", "member", true);
    });
    fireEvent.click(within(row, "Cancel"));
    await waitFor(() => {
      expect(actions.cancel).toHaveBeenCalledWith("i-pending");
    });
  });

  it("a failed invite says why under the field", async () => {
    const actions = noopActions();
    actions.invite = vi.fn(() => Promise.reject(new Error("This person is already a member.")));
    renderPanel({ actions });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "buyer@b.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This person is already a member.");
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText("Email")).toHaveValue("buyer@b.test");
  });

  it("a failed row action is shown", async () => {
    const actions = noopActions();
    actions.changeRole = vi.fn(() => Promise.reject(new Error("The role could not be changed.")));
    renderPanel({ actions });
    fireEvent.click(within(screen.getByTestId("member-row-m-buyer"), "Make admin"));
    expect(await screen.findByRole("alert")).toHaveTextContent("The role could not be changed.");
  });
});

// A click helper scoped to a single row: several rows carry the same button labels, so a bare getByRole would
// match more than one.
function within(row: HTMLElement, name: string): HTMLElement {
  const button = Array.from(row.querySelectorAll("button")).find((b) => b.textContent.trim() === name);
  if (!button) throw new Error(`no "${name}" button in row`);
  return button;
}
