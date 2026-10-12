import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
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
  it("region buttons disabled when region_locked", (): void => {
    const settings = createSettings({ region_locked: true });
    const onSave = vi.fn();

    const { unmount } = render(
      <SettingsForm settings={settings} readOnly={false} onSave={onSave} />,
    );

    const usButton = screen.getByRole("button", { name: "US" });
    const euButton = screen.getByRole("button", { name: "EU" });

    expect(usButton).toBeDisabled();
    expect(euButton).toBeDisabled();
    expect(screen.getByText("pinned, documents exist")).toBeInTheDocument();

    unmount();
  });

  it("styles the selected region, tax and autonomy options differently", (): void => {
    const settings = createSettings({ region: "eu", tax_default: "inclusive", autonomy_level: 1 });

    render(<SettingsForm settings={settings} readOnly={false} onSave={vi.fn()} />);

    const pairs: [string, string][] = [
      ["EU", "US"],
      ["Inclusive", "Exclusive"],
      ["1 Draft", "0 Copilot"],
    ];
    for (const [selected, other] of pairs) {
      const on = screen.getByRole("button", { name: selected });
      const off = screen.getByRole("button", { name: other });
      expect(on).toHaveAttribute("aria-pressed", "true");
      expect(on.className).toContain("border-fg");
      expect(off.className).not.toContain("border-fg");
      expect(on.className).not.toBe(off.className);
    }
  });

  it("buyer role renders inputs disabled and no save button", (): void => {
    const settings = createSettings();
    const onSave = vi.fn();

    const { unmount } = render(
      <SettingsForm settings={settings} readOnly={true} onSave={onSave} />,
    );

    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();

    const baseCurrencyInput = screen.getByDisplayValue("USD");
    expect(baseCurrencyInput).toBeDisabled();

    unmount();
  });

  it("a utc tenant renders UTC selected and saving unchanged keeps UTC", (): void => {
    render(<SettingsForm settings={createSettings({ timezone: "UTC" })} readOnly={false} onSave={vi.fn()} />);
    const select = screen.getByLabelText<HTMLSelectElement>(/Timezone/);
    expect(select.value).toBe("UTC");
    expect(select.selectedOptions[0]?.textContent).toBe("UTC");
    expect(select.options[0]?.value).toBe("UTC");
    expect(screen.queryByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("can select UTC again after choosing another zone", (): void => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(<SettingsForm settings={createSettings({ timezone: "Europe/Paris" })} readOnly={false} onSave={onSave} />);
    const select = screen.getByLabelText<HTMLSelectElement>(/Timezone/);
    fireEvent.change(select, { target: { value: "UTC" } });
    expect(select.value).toBe("UTC");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(onSave).toHaveBeenCalledWith({ timezone: "UTC" });
  });

  it("keeps a stored zone missing from the list and uses canonical names", (): void => {
    render(<SettingsForm settings={createSettings({ timezone: "Mars/Olympus" })} readOnly={false} onSave={vi.fn()} />);
    const select = screen.getByLabelText<HTMLSelectElement>(/Timezone/);
    expect(select.value).toBe("Mars/Olympus");
    const values = Array.from(select.options).map((o) => o.value);
    expect(values).not.toContain("Asia/Calcutta");
    expect(values).toContain("Asia/Kolkata");
  });

  it("selecting a timezone marks the form dirty and saveable", (): void => {
    const settings = createSettings();
    const onSave = vi.fn();

    const { unmount } = render(
      <SettingsForm settings={settings} readOnly={false} onSave={onSave} />,
    );

    const timezoneSelect = screen.getByLabelText(/Timezone/);
    fireEvent.change(timezoneSelect, { target: { value: "Pacific/Kiritimati" } });

    expect(screen.getByRole("button", { name: "Save" })).not.toBeDisabled();

    unmount();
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
    const settings = createSettings();
    const onSave = vi.fn((): Promise<void> => {
      return Promise.reject(
        new ApiError(
          422,
          "validation_error",
          "Validation failed",
          undefined,
          undefined,
          [
            {
              loc: ["body", "base_currency"],
              msg: "value is not a valid currency",
              type: "value_error",
            },
          ],
        ),
      );
    });

    const { unmount } = render(
      <SettingsForm settings={settings} readOnly={false} onSave={onSave} />,
    );

    const retentionInput = screen.getByDisplayValue("365");
    fireEvent.change(retentionInput, { target: { value: "180" } });

    const saveButton = screen.getByRole("button", { name: "Save" });
    expect(saveButton).not.toBeDisabled();

    fireEvent.click(saveButton);

    // Wait for the error message to appear
    const errorMessage = await screen.findByText(
      "value is not a valid currency",
    );
    expect(errorMessage).toBeInTheDocument();

    unmount();
  });

  // A fieldset's default min-inline-size is min-content, so without min-w-0 the
  // setup form refused to shrink below 505 px on a phone (#504).
  it("fieldsets and their button rows shrink to a 390 px screen", (): void => {
    const { container, unmount } = render(
      <SettingsForm settings={createSettings()} readOnly={false} onSave={vi.fn()} />,
    );

    const fieldsets = container.querySelectorAll("fieldset");
    expect(fieldsets.length).toBeGreaterThan(0);
    for (const fieldset of fieldsets) {
      expect(fieldset).toHaveClass("min-w-0");
      for (const row of fieldset.querySelectorAll("div.flex")) {
        expect(row).toHaveClass("flex-wrap");
      }
    }

    unmount();
  });
});
