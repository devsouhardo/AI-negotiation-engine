import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";

import { ApiError } from "@/api/client";

import { ProvisionTenantForm } from "./ProvisionTenantForm";

describe("ProvisionTenantForm", () => {
  it("starts from the settings defaults", (): void => {
    render(
      <ProvisionTenantForm organizationName="Fjord" onProvision={vi.fn()} />,
    );

    expect(screen.getByTestId("provision-tenant")).toBeInTheDocument();
    expect(screen.getByLabelText(/base currency/i)).toHaveValue("USD");
    expect(screen.getByLabelText(/region/i)).toHaveValue("us");
    expect(screen.getByLabelText(/region/i)).toHaveAccessibleDescription("Locks when the first document arrives.");
    expect(screen.getByLabelText(/keep data for/i)).toHaveValue(365);
    expect(screen.getByLabelText(/keep data for/i)).toHaveAccessibleDescription("30 days or more.");
  });

  it("sends the organization name and the week-one choices", async (): Promise<void> => {
    const onProvision = vi.fn().mockResolvedValue(undefined);
    render(
      <ProvisionTenantForm organizationName="Fjord" onProvision={onProvision} />,
    );

    fireEvent.change(screen.getByLabelText(/base currency/i), {
      target: { value: "EUR" },
    });
    fireEvent.change(screen.getByLabelText(/region/i), {
      target: { value: "eu" },
    });
    fireEvent.change(screen.getByLabelText(/keep data for/i), {
      target: { value: "90" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Set up organization" }));

    await waitFor(() => {
      expect(onProvision).toHaveBeenCalledWith({
        name: "Fjord",
        base_currency: "EUR",
        region: "eu",
        retention_days: 90,
      });
    });
  });

  it("refuses retention under 30 days without calling the API", (): void => {
    const onProvision = vi.fn();
    render(
      <ProvisionTenantForm organizationName="Fjord" onProvision={onProvision} />,
    );

    fireEvent.change(screen.getByLabelText(/keep data for/i), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Set up organization" }));

    expect(onProvision).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/keep data for/i)).toHaveAccessibleDescription(
      "Retention must be a whole number of at least 30 days.",
    );
  });

  it("shows the problem detail when the API refuses", async (): Promise<void> => {
    const onProvision = vi
      .fn()
      .mockRejectedValue(
        new ApiError(
          403,
          "forbidden",
          "Forbidden",
          "Only the organization owner can provision its tenant",
          undefined,
          undefined,
        ),
      );
    render(
      <ProvisionTenantForm organizationName="Fjord" onProvision={onProvision} />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Set up organization" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Only the organization owner can provision its tenant",
    );
  });
});
