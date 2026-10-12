import { useState } from "react";

import type { components } from "@/api/types";
import { isApiError } from "@/api/client";
import {
  authButtonClass,
  AuthError,
  AuthFieldFrame,
  authInputClass,
  describedBy,
} from "@/components/AuthPage";

export type ProvisionRequest = components["schemas"]["TenantProvisionRequest"];

// The currencies a week-one customer picks from; any other ISO code can be set later in settings.
const CURRENCIES = ["USD", "EUR", "GBP", "CAD", "AUD", "CHF", "SEK", "NOK", "DKK"];

const RETENTION_ERROR = "Retention must be a whole number of at least 30 days.";

function problemMessage(error: unknown): string {
  if (isApiError(error)) return error.detail ?? error.title;
  return "Unable to set up the organization.";
}

/** The owner's week-one choices: base currency, data region and how long data is kept. */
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
  const [retentionError, setRetentionError] = useState<string | undefined>();
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function submit(): Promise<void> {
    setError(null);
    const retentionDays = Number(retention);
    if (!Number.isInteger(retentionDays) || retentionDays < 30) {
      setRetentionError(RETENTION_ERROR);
      return;
    }
    setRetentionError(undefined);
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

  const currencyHint = "Every saving is shown in it.";
  const regionHint = "Locks when the first document arrives.";
  const retentionHint = "30 days or more.";

  return (
    <form
      data-testid="provision-tenant"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <AuthFieldFrame label="Base currency" htmlFor="base_currency" hint={currencyHint}>
        <select
          id="base_currency"
          value={currency}
          disabled={isSubmitting}
          onChange={(event) => {
            setCurrency(event.target.value);
          }}
          aria-describedby={describedBy("base_currency", { hint: currencyHint })}
          className={authInputClass({ locked: isSubmitting })}
        >
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {code}
            </option>
          ))}
        </select>
      </AuthFieldFrame>
      <AuthFieldFrame label="Data region" htmlFor="region" hint={regionHint}>
        <select
          id="region"
          value={region}
          disabled={isSubmitting}
          onChange={(event) => {
            setRegion(event.target.value === "eu" ? "eu" : "us");
          }}
          aria-describedby={describedBy("region", { hint: regionHint })}
          className={authInputClass({ locked: isSubmitting })}
        >
          <option value="us">US</option>
          <option value="eu">EU</option>
        </select>
      </AuthFieldFrame>
      <AuthFieldFrame
        label="Keep data for"
        htmlFor="retention_days"
        hint={retentionHint}
        error={retentionError}
      >
        <div className="relative">
          <input
            id="retention_days"
            type="number"
            min={30}
            step={1}
            value={retention}
            readOnly={isSubmitting}
            onChange={(event) => {
              setRetention(event.target.value);
              if (retentionError) setRetentionError(undefined);
            }}
            aria-invalid={retentionError ? true : undefined}
            aria-describedby={describedBy("retention_days", { hint: retentionHint, error: retentionError })}
            className={`${authInputClass({ error: Boolean(retentionError), locked: isSubmitting })} pr-12`}
          />
          <span aria-hidden="true" className="pointer-events-none absolute top-1/2 right-[11px] -translate-y-1/2 text-dim">
            days
          </span>
        </div>
      </AuthFieldFrame>
      <AuthError message={error} />
      <button type="submit" disabled={isSubmitting} className={authButtonClass()}>
        {isSubmitting ? "Setting up..." : "Set up organization"}
      </button>
    </form>
  );
}
