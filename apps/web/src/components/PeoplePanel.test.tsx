import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PeoplePanel, type PeopleActions } from "./PeoplePanel";

const members = [
  { id: "m-owner", role: "owner", userId: "u-owner", user: { name: "Olivia Owner", email: "owner@b.test" } },
  { id: "m-self", role: "admin", userId: "u-self", user: { name: "Signed In", email: "self@b.test" } },
  { id: "m-buyer", role: "member", userId: "u-buyer", user: { name: "Bea Buyer", email: "buyer@b.test" } },
];

const invitations = [
  { id: "i-pending", email: "pending@b.test", role: "member", status: "pending" },
  { id: "i-accepted", email: "accepted@b.test", role: "member", status: "accepted" },
  { id: "i-canceled", email: "canceled@b.test", role: "admin", status: "canceled" },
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
  it("admin sees the invite form", () => {
    renderPanel();
    const form = screen.getByRole("form", { name: "Invite member" });
    expect(form).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Invite" })).toBeInTheDocument();
  });

  it("buyer does not see the invite form or any management action", () => {
    renderPanel({ canManage: false });
    expect(screen.queryByRole("form", { name: "Invite member" })).not.toBeInTheDocument();
    for (const name of ["Invite", "Make admin", "Make buyer", "Remove", "Resend", "Cancel"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  it("lists only pending invitations", () => {
    renderPanel();
    expect(screen.getByText(/pending@b\.test/)).toBeInTheDocument();
    expect(screen.queryByText(/accepted@b\.test/)).not.toBeInTheDocument();
    expect(screen.queryByText(/canceled@b\.test/)).not.toBeInTheDocument();
  });

  it("invite sends the email and the chosen role", async () => {
    const actions = renderPanel();
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@b.test" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "admin" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    await waitFor(() => {
      expect(actions.invite).toHaveBeenCalledTimes(1);
    });
    expect(actions.invite).toHaveBeenCalledWith("new@b.test", "admin");
  });

  it("promote needs a confirmation", async () => {
    const actions = renderPanel();
    const row = screen.getByTestId("member-row-m-buyer");
    fireEvent.click(within(row, "Make admin"));
    expect(actions.changeRole).not.toHaveBeenCalled();
    fireEvent.click(within(row, "Confirm"));
    await waitFor(() => {
      expect(actions.changeRole).toHaveBeenCalledWith("m-buyer", "admin");
    });
  });

  it("a confirmation can be cancelled without acting", () => {
    const actions = renderPanel();
    const row = screen.getByTestId("member-row-m-buyer");
    fireEvent.click(within(row, "Make admin"));
    fireEvent.click(within(row, "Cancel"));
    expect(actions.changeRole).not.toHaveBeenCalled();
  });

  it("remove needs a confirmation", async () => {
    const actions = renderPanel();
    const row = screen.getByTestId("member-row-m-buyer");
    fireEvent.click(within(row, "Remove"));
    expect(actions.remove).not.toHaveBeenCalled();
    fireEvent.click(within(row, "Confirm"));
    await waitFor(() => {
      expect(actions.remove).toHaveBeenCalledWith("m-buyer");
    });
  });

  it("owner and the signed-in user have no role or remove actions", () => {
    renderPanel();
    const owner = screen.getByTestId("member-row-m-owner");
    const self = screen.getByTestId("member-row-m-self");
    for (const row of [owner, self]) {
      expect(row.querySelector("button")).toBeNull();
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

  it("shows the error when an invite fails", async () => {
    const actions = noopActions();
    actions.invite = vi.fn(() => Promise.reject(new Error("The invitation email could not be sent. Try again later.")));
    renderPanel({ actions });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "new@b.test" } });
    fireEvent.click(screen.getByRole("button", { name: "Invite" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The invitation email could not be sent. Try again later.");
  });
});

// A click helper scoped to a single row: several rows carry the same button labels, so a bare getByRole would
// match more than one.
function within(row: HTMLElement, name: string): HTMLElement {
  const button = Array.from(row.querySelectorAll("button")).find((b) => b.textContent.trim() === name);
  if (!button) throw new Error(`no "${name}" button in row`);
  return button;
}
