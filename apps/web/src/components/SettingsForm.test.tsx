import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import type { ReactNode } from "react";

vi.mock("@tanstack/react-router", () => ({
  Link: ({ to, children, className }: { to: string; children: ReactNode; className?: string }) => (
    <a href={to} className={className}>
      {children}
    </a>
  ),
}));

import { SettingsForm } from "./SettingsForm";
import type { Settings } from "@/lib/settings";
import { ApiError } from "@/api/client";

const createSettings = (overrides?: Partial<Settings>): Settings => ({
  id: "11111111-1111-1111-1111-111111111111",
  tenant_id: "22222222-2222-2222-2222-222222222222",
  base_currency: "USD",
  region: "us",
  timezone: "UTC",
  region_locked: false,
  region_locked_at: null,
  retention_days: 365,
  tax_default: "exclusive",
  digest_enabled: false,
  autonomy_level: 0,
  won_definition: "Supplier-written confirmation",
  single_site: false,
  compare_across_sites: false,
  checklist: {},
  score_weights: { price: 40, accuracy: 25, responsiveness: 20, compliance: 15 },
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...overrides,
});

describe("SettingsForm", () => {
  it("a locked region shows where documents live and offers no region buttons", (): void => {
    render(<SettingsForm settings={createSettings({ region_locked: true })} readOnly={false} onSave={vi.fn()} />);

    expect(screen.getByText("Locked: documents exist")).toBeInTheDocument();
    expect(screen.getByText("US")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "US" })).toBeNull();
    expect(screen.queryByRole("button", { name: "EU" })).toBeNull();
  });

  it("before the first document the region is a choice", (): void => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<SettingsForm settings={createSettings()} readOnly={false} onSave={onSave} />);

    expect(screen.getByRole("group", { name: "Data region" })).toHaveAccessibleDescription(
      "locks when the first document arrives",
    );
    fireEvent.click(screen.getByRole("button", { name: "EU" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith({ region: "eu" });
  });

  it("fills the chosen region and tax option", (): void => {
    render(
      <SettingsForm settings={createSettings({ region: "eu", tax_default: "inclusive" })} readOnly={false} onSave={vi.fn()} />,
    );

    for (const [selected, other] of [
      ["EU", "US"],
      ["Inclusive", "Exclusive"],
    ] as const) {
      const on = screen.getByRole("button", { name: selected });
      const off = screen.getByRole("button", { name: other });
      expect(on).toHaveAttribute("aria-pressed", "true");
      expect(off).toHaveAttribute("aria-pressed", "false");
      expect(on.className).toContain("bg-fg");
      expect(off.className).not.toContain("bg-fg");
    }
  });

  it("each control says what it changes", (): void => {
    render(<SettingsForm settings={createSettings()} readOnly={false} onSave={vi.fn()} />);

    expect(screen.getByLabelText("Base currency")).toHaveAccessibleDescription("one per workspace");
    expect(screen.getByLabelText("Timezone")).toHaveAccessibleDescription("every date and time is shown in it");
    expect(screen.getByLabelText("Keep data for")).toHaveAccessibleDescription("30 to 36,500 days");
    expect(screen.getByRole("group", { name: "Tax on prices" })).toHaveAccessibleDescription(
      "confirmed when mapping a spreadsheet",
    );
    expect(screen.getByRole("switch", { name: "Weekly digest" })).toHaveAccessibleDescription(
      "for everyone; each person can opt out",
    );
    expect(screen.getByLabelText("A deal is won when")).toHaveAccessibleDescription("what counts as agreed");
    expect(screen.getByRole("switch", { name: "Single site" })).toHaveAccessibleDescription(
      "no need to pick a site on documents",
    );
    expect(screen.getByText("Not available")).toBeInTheDocument();
  });

  it("shows the autonomy level read only, set in Policy", (): void => {
    render(<SettingsForm settings={createSettings({ autonomy_level: 1 })} readOnly={false} onSave={vi.fn()} />);

    expect(screen.getByText("Level 1, Draft")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Change in Policy" })).toHaveAttribute("href", "/policy");
    expect(screen.queryByRole("button", { name: /draft|copilot|bounded/i })).toBeNull();
  });

  it("a switch saves its new value", (): void => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<SettingsForm settings={createSettings({ digest_enabled: false })} readOnly={false} onSave={onSave} />);

    const digest = screen.getByRole("switch", { name: "Weekly digest" });
    fireEvent.click(digest);
    expect(digest).toHaveAttribute("aria-checked", "true");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith({ digest_enabled: true });
  });

  it("buyer role renders inputs disabled and no save button", (): void => {
    render(<SettingsForm settings={createSettings()} readOnly={true} onSave={vi.fn()} />);

    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByDisplayValue("USD")).toBeDisabled();
    expect(screen.getByRole("switch", { name: "Weekly digest" })).toBeDisabled();
  });

  it("a utc tenant renders UTC selected and saving unchanged keeps UTC", (): void => {
    render(<SettingsForm settings={createSettings({ timezone: "UTC" })} readOnly={false} onSave={vi.fn()} />);
    const select = screen.getByLabelText<HTMLSelectElement>("Timezone");
    expect(select.value).toBe("UTC");
    expect(select.selectedOptions[0]?.textContent).toBe("UTC");
    expect(select.options[0]?.value).toBe("UTC");
    expect(screen.queryByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("can select UTC again after choosing another zone", (): void => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<SettingsForm settings={createSettings({ timezone: "Europe/Paris" })} readOnly={false} onSave={onSave} />);
    const select = screen.getByLabelText<HTMLSelectElement>("Timezone");
    fireEvent.change(select, { target: { value: "UTC" } });
    expect(select.value).toBe("UTC");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith({ timezone: "UTC" });
  });

  it("keeps a stored zone missing from the list and uses canonical names", (): void => {
    render(<SettingsForm settings={createSettings({ timezone: "Mars/Olympus" })} readOnly={false} onSave={vi.fn()} />);
    const select = screen.getByLabelText<HTMLSelectElement>("Timezone");
    expect(select.value).toBe("Mars/Olympus");
    const values = Array.from(select.options).map((o) => o.value);
    expect(values).not.toContain("Asia/Calcutta");
    expect(values).toContain("Asia/Kolkata");
  });

  it("selecting a timezone marks the form dirty and saveable", (): void => {
    render(<SettingsForm settings={createSettings()} readOnly={false} onSave={vi.fn()} />);

    fireEvent.change(screen.getByLabelText("Timezone"), { target: { value: "Pacific/Kiritimati" } });

    expect(screen.getByRole("button", { name: "Save" })).not.toBeDisabled();
  });

  it("keeps Saved and takes the server's values when the saved settings come back", async (): Promise<void> => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(
      <SettingsForm settings={createSettings()} readOnly={false} onSave={onSave} />,
    );
    fireEvent.change(screen.getByDisplayValue("365"), { target: { value: "180" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByTestId("saved")).toBeInTheDocument();

    rerender(
      <SettingsForm settings={createSettings({ retention_days: 180, timezone: "Europe/Paris" })} readOnly={false} onSave={onSave} />,
    );
    expect(screen.getByTestId("saved")).toBeInTheDocument();
    expect(screen.getByDisplayValue("180")).toBeInTheDocument();
    expect(screen.getByRole("combobox")).toHaveValue("Europe/Paris");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("422 problem details maps to the field message", async (): Promise<void> => {
    const onSave = vi.fn((): Promise<void> =>
      Promise.reject(
        new ApiError(422, "validation_error", "Validation failed", undefined, undefined, [
          { loc: ["body", "base_currency"], msg: "value is not a valid currency", type: "value_error" },
        ]),
      ),
    );
    render(<SettingsForm settings={createSettings()} readOnly={false} onSave={onSave} />);

    fireEvent.change(screen.getByDisplayValue("365"), { target: { value: "180" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("value is not a valid currency")).toBeInTheDocument();
    expect(screen.getByLabelText("Base currency")).toHaveAttribute("aria-invalid", "true");
  });
});
