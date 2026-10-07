import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  signUpEmail: vi.fn(),
  navigate: vi.fn(),
}));

vi.mock("@/lib/auth", async (orig) => ({
  ...(await orig<typeof import("@/lib/auth")>()),
  authClient: { signUp: { email: mocks.signUpEmail } },
}));

vi.mock("@tanstack/react-router", () => ({
  createFileRoute: () => (options: Record<string, unknown>) => ({
    ...options,
    useSearch: () => ({}),
  }),
  Link: ({ children }: { children: ReactNode }) => <a>{children}</a>,
  useNavigate: () => mocks.navigate,
}));

import { SignUp } from "./sign-up";

describe("SignUp", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("sign-up with a blank name shows an inline error and sends nothing", async () => {
    render(<SignUp />);

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "   " } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "user@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret1234" } });

    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    // #667 shows the message inline under the field (no role=alert banner)
    // and moves focus to it.
    expect(await screen.findByText("Enter your name.")).toBeInTheDocument();
    expect(screen.getByLabelText("Name")).toHaveFocus();
    expect(mocks.signUpEmail).not.toHaveBeenCalled();
  });

  it("trims whitespace from the name when sending", async () => {
    mocks.signUpEmail.mockResolvedValueOnce({ data: { user: { id: "1" } } });
    render(<SignUp />);

    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "  Maya  " } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "user@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "secret1234" } });

    fireEvent.click(screen.getByRole("button", { name: "Create account" }));

    await waitFor(() => {
      expect(mocks.signUpEmail).toHaveBeenCalledWith(
        expect.objectContaining({
          name: "Maya",
          email: "user@example.com",
          password: "secret1234",
        }),
      );
    });
  });

  it("caps name length and relies on inline validation instead of native required", () => {
    render(<SignUp />);

    // The form is noValidate with custom inline messages (#667), so native
    // `required` would be inert and is not set; maxlength still caps the name.
    expect(screen.getByLabelText("Name")).toHaveAttribute("maxlength", "100");
    expect(screen.getByRole("button", { name: "Create account" }).closest("form")).toHaveAttribute("novalidate");
  });
});
