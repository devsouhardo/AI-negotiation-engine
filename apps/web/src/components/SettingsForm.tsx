import { Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import type { ReactElement, ReactNode } from "react";

import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import type { DraftField, FieldMessages, Settings, SettingsDraft } from "@/lib/settings";
import {
  DRAFT_FIELDS,
  RETENTION_MAX_DAYS,
  WON_DEFINITION_MAX_LENGTH,
  settingsDiff,
  toDraft,
  validateSettings,
} from "@/lib/settings";
import { segmentClass } from "@/lib/toggle";

// ICU still reports some legacy alias names; show the canonical IANA name.
const LEGACY_TIMEZONES: Record<string, string> = {
  "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
  "America/Catamarca": "America/Argentina/Catamarca",
  "America/Cordoba": "America/Argentina/Cordoba",
  "America/Jujuy": "America/Argentina/Jujuy",
  "America/Mendoza": "America/Argentina/Mendoza",
  "America/Indianapolis": "America/Indiana/Indianapolis",
  "America/Louisville": "America/Kentucky/Louisville",
  "America/Godthab": "America/Nuuk",
  "Asia/Calcutta": "Asia/Kolkata",
  "Asia/Katmandu": "Asia/Kathmandu",
  "Asia/Rangoon": "Asia/Yangon",
  "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Atlantic/Faeroe": "Atlantic/Faroe",
  "Europe/Kiev": "Europe/Kyiv",
  "Pacific/Enderbury": "Pacific/Kanton",
  "Pacific/Ponape": "Pacific/Pohnpei",
  "Pacific/Truk": "Pacific/Chuuk",
};

const TIMEZONES: string[] = [
  "UTC",
  ...Array.from(
    new Set(
      Intl.supportedValuesOf("timeZone")
        .map((tz) => LEGACY_TIMEZONES[tz] ?? tz)
        .filter((tz) => tz !== "UTC"),
    ),
  ).sort(),
];

function timezoneOptions(stored: string): string[] {
  return stored && !TIMEZONES.includes(stored) ? [stored, ...TIMEZONES] : TIMEZONES;
}

export type SettingsFormProps = {
  settings: Settings;
  readOnly: boolean;
  onSave: (patch: Partial<SettingsDraft>) => Promise<void>;
};

/** The workspace rows on /setup: each control says what it changes; one Save sends what changed. */
export function SettingsForm({
  settings,
  readOnly,
  onSave,
}: SettingsFormProps): ReactElement {
  const [draft, setDraft] = useState<SettingsDraft>(toDraft(settings));
  // Re-seed the draft when the server's values change (fresh data replacing a cached copy
  // restored on reload, or the saved values coming back) without remounting, so "Saved" stays.
  const [seed, setSeed] = useState(settings);
  if (seed !== settings) {
    setSeed(settings);
    setDraft(toDraft(settings));
  }
  const [serverMessages, setServerMessages] = useState<FieldMessages>({});
  const [regionMessage, setRegionMessage] = useState<string | null>(null);
  const [formMessage, setFormMessage] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const messages = { ...validateSettings(draft), ...serverMessages };
  const patch = settingsDiff(toDraft(settings), draft);
  const canSave =
    !readOnly &&
    Object.keys(validateSettings(draft)).length === 0 &&
    Object.keys(patch).length > 0;

  useEffect(() => {
    if (!saved) return;
    const timer = setTimeout(() => {
      setSaved(false);
    }, 3000);
    return () => {
      clearTimeout(timer);
    };
  }, [saved]);

  const handleFieldChange = (
    field: (typeof DRAFT_FIELDS)[number],
    value: unknown,
  ): void => {
    setDraft((prev) => ({ ...prev, [field]: value }));
    if (serverMessages[field]) {
      setServerMessages((prev) => {
        // eslint-disable-next-line @typescript-eslint/no-unused-vars
        const { [field]: _, ...rest } = prev;
        return rest;
      });
    }
    setSaved(false);
  };

  const handleSubmit = async (e: React.SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    try {
      await onSave(patch);
      setSaved(true);
      setServerMessages({});
      setRegionMessage(null);
      setFormMessage(null);
    } catch (error) {
      if (isApiError(error)) {
        if (error.status === 422) {
          const fieldErrors: FieldMessages = {};
          if (error.errors) {
            for (const err of error.errors) {
              const fieldName = err.loc[err.loc.length - 1];
              if (
                typeof fieldName === "string" &&
                DRAFT_FIELDS.includes(
                  fieldName as (typeof DRAFT_FIELDS)[number],
                )
              ) {
                fieldErrors[fieldName as (typeof DRAFT_FIELDS)[number]] =
                  err.msg;
              }
            }
          }
          setServerMessages(fieldErrors);
        } else if (error.status === 409 && error.type === "region_locked") {
          setRegionMessage(error.detail ?? error.title);
        } else if (error.status === 403) {
          setFormMessage("Admin only");
        } else {
          setFormMessage(error.message);
        }
      } else {
        setFormMessage(error instanceof Error ? error.message : "Save failed");
      }
    }
  };

  const fieldError = (field: DraftField): ReactElement | null =>
    messages[field] ? (
      <p id={`${field}-error`} className="mt-1 text-[11.5px] text-bad">
        {messages[field]}
      </p>
    ) : null;
  // The hint says what the control changes; an error, when there is one, is read after it.
  const describedBy = (field: DraftField): string =>
    messages[field] ? `${field}-hint ${field}-error` : `${field}-hint`;

  return (
    <form
      onSubmit={(e) => {
        void handleSubmit(e);
      }}
      className="text-xs"
    >
      <Row field="base_currency" label="Base currency" hint="one per workspace">
        <input
          id="base_currency"
          type="text"
          value={draft.base_currency || ""}
          onChange={(e) => {
            handleFieldChange("base_currency", e.target.value.toUpperCase());
          }}
          disabled={readOnly}
          aria-invalid={!!messages.base_currency}
          aria-describedby={describedBy("base_currency")}
          className={`${INPUT} w-[120px]`}
        />
        {fieldError("base_currency")}
      </Row>

      <Row field="region" label="Data region" hint="locks when the first document arrives" group>
        {settings.region_locked ? (
          <p>
            <span className="inline-block w-[120px] rounded-md border border-dashed border-line px-2.5 py-1 text-mut">
              {settings.region.toUpperCase()}
            </span>
            <span className="ml-2 text-dim">Locked: documents exist</span>
          </p>
        ) : (
          <Segmented
            field="region"
            options={REGIONS}
            value={draft.region}
            disabled={readOnly}
            onChange={(value) => {
              handleFieldChange("region", value);
            }}
          />
        )}
        {regionMessage && <p className="mt-1 text-[11.5px] text-bad">{regionMessage}</p>}
      </Row>

      <Row field="timezone" label="Timezone" hint="every date and time is shown in it">
        <select
          id="timezone"
          value={draft.timezone || ""}
          onChange={(e) => {
            handleFieldChange("timezone", e.target.value);
          }}
          disabled={readOnly}
          aria-invalid={!!messages.timezone}
          aria-describedby={describedBy("timezone")}
          className={`${INPUT} w-60 max-w-full`}
        >
          {timezoneOptions(draft.timezone).map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </select>
        {fieldError("timezone")}
      </Row>

      <Row field="retention_days" label="Keep data for" hint="30 to 36,500 days">
        <span className="inline-flex items-center gap-2">
          <input
            id="retention_days"
            type="number"
            min={30}
            max={RETENTION_MAX_DAYS}
            value={draft.retention_days || ""}
            onChange={(e) => {
              handleFieldChange("retention_days", Number(e.target.value));
            }}
            disabled={readOnly}
            aria-invalid={!!messages.retention_days}
            aria-describedby={describedBy("retention_days")}
            className={`${INPUT} w-[120px]`}
          />
          <span className="text-mut">days</span>
        </span>
        {fieldError("retention_days")}
      </Row>

      <Row field="tax_default" label="Tax on prices" hint="confirmed when mapping a spreadsheet" group>
        <Segmented
          field="tax_default"
          options={TAX}
          value={draft.tax_default}
          disabled={readOnly}
          onChange={(value) => {
            handleFieldChange("tax_default", value);
          }}
        />
      </Row>

      <Row field="digest_enabled" label="Weekly digest" hint="for everyone; each person can opt out">
        <Switch
          field="digest_enabled"
          checked={draft.digest_enabled}
          disabled={readOnly}
          onChange={(value) => {
            handleFieldChange("digest_enabled", value);
          }}
        />
      </Row>

      <Row field="won_definition" label="A deal is won when" hint="what counts as agreed">
        <input
          id="won_definition"
          type="text"
          value={draft.won_definition || ""}
          onChange={(e) => {
            handleFieldChange("won_definition", e.target.value);
          }}
          disabled={readOnly}
          maxLength={WON_DEFINITION_MAX_LENGTH}
          aria-invalid={!!messages.won_definition}
          aria-describedby={describedBy("won_definition")}
          className={`${INPUT} w-full`}
        />
        {fieldError("won_definition")}
      </Row>

      <Row field="single_site" label="Single site" hint="no need to pick a site on documents">
        <Switch
          field="single_site"
          checked={draft.single_site}
          disabled={readOnly}
          onChange={(value) => {
            handleFieldChange("single_site", value);
          }}
        />
      </Row>

      {/* Set only in Policy (#795), so one screen owns it. */}
      <Row field="autonomy_level" label="How much APRON does alone" hint="set in Policy" group>
        <p>
          {AUTONOMY_LEVELS[settings.autonomy_level] ?? `Level ${settings.autonomy_level.toString()}`}
          <Link to="/policy" className="ml-2 underline decoration-[#555] underline-offset-2 hover:decoration-fg">
            Change in Policy
          </Link>
        </p>
      </Row>

      <Row field="benchmark" label="Benchmark across customers" group>
        <p className="text-dim">Not available</p>
      </Row>

      {formMessage && <p className="mt-3 text-bad">{formMessage}</p>}

      {readOnly ? null : (
        <div className="mt-3 flex items-center gap-2 md:pl-[208px]">
          <button type="submit" disabled={!canSave} className={buttonClass("primary")}>
            Save
          </button>
          {saved && (
            <span data-testid="saved" className="animate-fade text-ok">
              Saved
            </span>
          )}
        </div>
      )}
    </form>
  );
}

const INPUT =
  "rounded-md border border-line bg-bg px-2.5 py-1 text-xs text-fg disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-bad";

const REGIONS = [
  ["us", "US"],
  ["eu", "EU"],
] as const;

const TAX = [
  ["exclusive", "Exclusive"],
  ["inclusive", "Inclusive"],
  ["unknown", "Unknown"],
] as const;

const AUTONOMY_LEVELS: Partial<Record<number, string>> = {
  0: "Level 0, Copilot",
  1: "Level 1, Draft",
  2: "Level 2, Bounded execution",
};

/**
 * One workspace setting: its name and what it changes on the left, the control on the right; stacked on a
 * phone. `group` names a set of controls (or plain text) rather than labelling a single input.
 */
function Row({
  field,
  label,
  hint,
  group = false,
  children,
}: {
  field: string;
  label: string;
  hint?: string;
  group?: boolean;
  children: ReactNode;
}): ReactElement {
  return (
    <div className="grid gap-x-[18px] gap-y-1.5 border-b border-line/50 py-2.5 md:grid-cols-[190px_minmax(0,1fr)]">
      <div>
        {group ? (
          <span id={`${field}-label`} className="block font-medium">
            {label}
          </span>
        ) : (
          <label htmlFor={field} className="block font-medium">
            {label}
          </label>
        )}
        {hint ? (
          <p id={`${field}-hint`} className="text-[11px] text-dim">
            {hint}
          </p>
        ) : null}
      </div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** Option buttons joined into one control; the group is named by its row's label and hint. */
function Segmented<Value extends string>({
  field,
  options,
  value,
  disabled,
  onChange,
}: {
  field: string;
  options: readonly (readonly [Value, string])[];
  value: Value;
  disabled: boolean;
  onChange: (value: Value) => void;
}): ReactElement {
  return (
    <div
      role="group"
      aria-labelledby={`${field}-label`}
      aria-describedby={`${field}-hint`}
      className="inline-flex flex-wrap overflow-hidden rounded-md border border-line"
    >
      {options.map(([option, text]) => (
        <button
          key={option}
          type="button"
          aria-pressed={value === option}
          disabled={disabled}
          onClick={() => {
            onChange(option);
          }}
          className={`border-r border-line px-2.5 py-1 last:border-r-0 disabled:cursor-not-allowed disabled:opacity-50 ${segmentClass(value === option)}`}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** An on/off switch, labelled by its row. */
function Switch({
  field,
  checked,
  disabled,
  onChange,
}: {
  field: string;
  checked: boolean;
  disabled: boolean;
  onChange: (checked: boolean) => void;
}): ReactElement {
  return (
    <button
      id={field}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-describedby={`${field}-hint`}
      disabled={disabled}
      onClick={() => {
        onChange(!checked);
      }}
      className={`relative mt-0.5 block h-4 w-7 rounded-full transition-colors duration-150 disabled:cursor-not-allowed disabled:opacity-40 ${checked ? "bg-fg" : "bg-[#2a2a2a]"}`}
    >
      <span
        aria-hidden="true"
        className={`absolute top-0.5 size-3 rounded-full transition-[left] duration-150 ${checked ? "left-3.5 bg-bg" : "left-0.5 bg-idle"}`}
      />
    </button>
  );
}
