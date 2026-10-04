import { useState } from "react";

import type { components } from "@/api/types";
import { isApiError } from "@/api/client";
import { AuthError } from "@/components/AuthPage";

export type ProvisionRequest = components["schemas"]["TenantProvisionRequest"];

// The currencies a week-one customer picks from; any other ISO code can be set later in settings.
const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "CHF", "SEK", "NOK", "DKK"];

const fieldClass =
  "border border-line bg-bg px-2.5 py-2 text-sm text-fg outline-none focus:border-acc";

function problemMessage(error: unknown): string {
  if (isApiError(error)) return error.detail ?? error.title;
  return "Unable to provision the organization";
}

export function ProvisionTenantForm({
  organizationName,
  onProvision,
}: {
  organizationName: string;
  onProvision: (body: ProvisionRequest) => Promise<void>;
}) {
  const [currency, setCurrency] = useState("USD");
  const [region, setRegion] = useState<ProvisionRequest["region"]>("us");
  const [retention, setRetention] = useState("365");
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    setError(null);
    const retentionDays = Number(retention);
    if (!Number.isInteger(retentionDays) || retentionDays < 30) {
      setError("Retention must be a whole number of at least 30 days.");
      return;
    }
    setIsSubmitting(true);
    try {
      await onProvision({
        name: organizationName,
        base_currency: currency,
        region,
        retention_days: retentionDays,
      });
    } catch (submitError) {
      setError(problemMessage(submitError));
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <form
      data-testid="provision-tenant"
      className="grid gap-4"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <p className="text-xs text-mut">
        Organization <span className="text-fg">{organizationName}</span>
      </p>
      <label className="grid gap-1.5 text-xs text-mut" htmlFor="base_currency">
        Base currency
        <select
          id="base_currency"
          value={currency}
          onChange={(event) => {
            setCurrency(event.target.value);
          }}
          className={fieldClass}
        >
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {code}
            </option>
          ))}
        </select>
      </label>
      <label className="grid gap-1.5 text-xs text-mut" htmlFor="region">
        Region
        <select
          id="region"
          value={region}
          onChange={(event) => {
            setRegion(event.target.value as ProvisionRequest["region"]);
          }}
          className={fieldClass}
        >
          <option value="us">US</option>
          <option value="eu">EU</option>
        </select>
      </label>
      <label className="grid gap-1.5 text-xs text-mut" htmlFor="retention_days">
        Retention (days)
        <input
          id="retention_days"
          type="number"
          value={retention}
          onChange={(event) => {
            setRetention(event.target.value);
          }}
          className={fieldClass}
        />
      </label>
      <p className="text-xs text-mut">
        Region locks after the first document is ingested.
      </p>
      <AuthError message={error} />
      <button
        type="submit"
        disabled={isSubmitting}
        className="border border-fg px-3 py-2 text-xs text-fg hover:bg-fg hover:text-bg disabled:cursor-wait disabled:opacity-50"
      >
        {isSubmitting ? "Provisioning..." : "Provision organization"}
      </button>
    </form>
  );
}
