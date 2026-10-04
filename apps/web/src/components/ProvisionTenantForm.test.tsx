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
    expect(screen.getByText("Fjord")).toBeInTheDocument();
    expect(screen.getByLabelText(/base currency/i)).toHaveValue("USD");
    expect(screen.getByLabelText(/region/i)).toHaveValue("us");
    expect(screen.getByLabelText(/retention/i)).toHaveValue(365);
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
    fireEvent.change(screen.getByLabelText(/retention/i), {
      target: { value: "90" },
    });
    fireEvent.click(screen.getByRole("button", { name: /provision/i }));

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

    fireEvent.change(screen.getByLabelText(/retention/i), {
      target: { value: "10" },
    });
    fireEvent.click(screen.getByRole("button", { name: /provision/i }));

    expect(onProvision).not.toHaveBeenCalled();
    expect(screen.getByText(/at least 30 days/i)).toBeInTheDocument();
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

    fireEvent.click(screen.getByRole("button", { name: /provision/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Only the organization owner can provision its tenant",
    );
  });
});
