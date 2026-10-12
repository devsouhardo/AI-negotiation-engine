import { useEffect, useState } from "react";
import type { ReactElement } from "react";
import type { Settings, SettingsDraft, FieldMessages } from "@/lib/settings";
import {
  toDraft,
  validateSettings,
  settingsDiff,
  DRAFT_FIELDS,
  WON_DEFINITION_MAX_LENGTH,
} from "@/lib/settings";
import { isApiError } from "@/api/client";
import { buttonClass } from "@/components/ui/button";
import { pressedClass } from "@/lib/toggle";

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

  return (
    <form
      onSubmit={(e) => {
        void handleSubmit(e);
      }}
      className="space-y-5"
    >
      <label className="block">
        <span className="text-xs font-semibold">Base currency</span>
        <p className="text-xs text-mut mb-1">
          One per workspace. Savings show in it; other currencies convert at
          the stored rate.
        </p>
        <input
          id="base_currency"
          type="text"
          value={draft.base_currency || ""}
          onChange={(e) => {
            handleFieldChange("base_currency", e.target.value.toUpperCase());
          }}
          disabled={readOnly}
          aria-invalid={!!messages.base_currency}
          aria-describedby={
            messages.base_currency ? "base_currency-error" : undefined
          }
          className="w-full px-2 py-1 border border-line text-xs bg-bg text-fg"
        />
        {messages.base_currency && (
          <p id="base_currency-error" className="mt-1 text-xs text-bad">
            {messages.base_currency}
          </p>
        )}
      </label>

      <fieldset className="min-w-0 space-y-2">
        <legend className="text-xs font-semibold">Processing region</legend>
        <p className="text-xs text-mut">
          Where documents are stored and read. Choose before the first import.
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={draft.region === "us"}
            disabled={readOnly || settings.region_locked}
            onClick={() => {
              handleFieldChange("region", "us");
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.region === "us")}`}
          >
            US
          </button>
          <button
            type="button"
            aria-pressed={draft.region === "eu"}
            disabled={readOnly || settings.region_locked}
            onClick={() => {
              handleFieldChange("region", "eu");
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.region === "eu")}`}
          >
            EU
          </button>
        </div>
        {settings.region_locked && (
          <p className="text-xs text-mut">pinned, documents exist</p>
        )}
        {regionMessage && <p className="text-xs text-bad">{regionMessage}</p>}
      </fieldset>

      <label className="block">
        <span className="text-xs font-semibold">Timezone</span>
        <p className="text-xs text-mut mb-1">Every date and time is shown in it.</p>
        <select
          id="timezone"
          value={draft.timezone || ""}
          onChange={(e) => {
            handleFieldChange("timezone", e.target.value);
          }}
          disabled={readOnly}
          aria-invalid={!!messages.timezone}
          aria-describedby={messages.timezone ? "timezone-error" : undefined}
          className="w-full px-2 py-1 border border-line text-xs bg-bg text-fg"
        >
          {timezoneOptions(draft.timezone).map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </select>
        {messages.timezone && (
          <p id="timezone-error" className="mt-1 text-xs text-bad">
            {messages.timezone}
          </p>
        )}
      </label>

      <label className="block">
        <span className="text-xs font-semibold">Retention days</span>
        <p className="text-xs text-mut mb-1">
          How long documents are kept, 30 to 36,500 days.
        </p>
        <input
          id="retention_days"
          type="number"
          min={30}
          value={draft.retention_days || ""}
          onChange={(e) => {
            handleFieldChange("retention_days", Number(e.target.value));
          }}
          disabled={readOnly}
          aria-invalid={!!messages.retention_days}
          aria-describedby={
            messages.retention_days ? "retention_days-error" : undefined
          }
          className="w-full px-2 py-1 border border-line text-xs bg-bg text-fg"
        />
        {messages.retention_days && (
          <p id="retention_days-error" className="mt-1 text-xs text-bad">
            {messages.retention_days}
          </p>
        )}
      </label>

      <fieldset className="min-w-0 space-y-2">
        <legend className="text-xs font-semibold">Tax convention</legend>
        <p className="text-xs text-mut">
          Whether supplier prices include tax. Confirmed again for each
          spreadsheet you import.
        </p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={draft.tax_default === "exclusive"}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("tax_default", "exclusive");
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.tax_default === "exclusive")}`}
          >
            Exclusive
          </button>
          <button
            type="button"
            aria-pressed={draft.tax_default === "inclusive"}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("tax_default", "inclusive");
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.tax_default === "inclusive")}`}
          >
            Inclusive
          </button>
          <button
            type="button"
            aria-pressed={draft.tax_default === "unknown"}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("tax_default", "unknown");
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.tax_default === "unknown")}`}
          >
            Unknown
          </button>
        </div>
      </fieldset>

      <label className="flex items-center gap-2">
        <input
          id="digest_enabled"
          type="checkbox"
          checked={draft.digest_enabled || false}
          onChange={(e) => {
            handleFieldChange("digest_enabled", e.target.checked);
          }}
          disabled={readOnly}
          className="w-4 h-4 border border-line"
        />
        <span className="text-xs font-semibold">Weekly digest</span>
      </label>

      <fieldset className="min-w-0 space-y-2">
        <legend className="text-xs font-semibold">Autonomy level</legend>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            aria-pressed={draft.autonomy_level === 0}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("autonomy_level", 0);
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.autonomy_level === 0)}`}
          >
            0 Copilot
          </button>
          <button
            type="button"
            aria-pressed={draft.autonomy_level === 1}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("autonomy_level", 1);
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.autonomy_level === 1)}`}
          >
            1 Draft
          </button>
          <button
            type="button"
            aria-pressed={draft.autonomy_level === 2}
            disabled={readOnly}
            onClick={() => {
              handleFieldChange("autonomy_level", 2);
            }}
            className={`px-3 py-1 border text-xs disabled:opacity-50 disabled:cursor-not-allowed ${pressedClass(draft.autonomy_level === 2)}`}
          >
            2 Bounded execution
          </button>
        </div>
        {messages.autonomy_level && (
          <p className="text-xs text-bad">{messages.autonomy_level}</p>
        )}
      </fieldset>

      <label className="block">
        <span className="text-xs font-semibold">Won definition</span>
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
          aria-describedby={
            messages.won_definition ? "won_definition-error" : undefined
          }
          className="w-full px-2 py-1 border border-line text-xs bg-bg text-fg mt-1"
        />
        {messages.won_definition && (
          <p id="won_definition-error" className="mt-1 text-xs text-bad">
            {messages.won_definition}
          </p>
        )}
      </label>

      <label className="flex items-center gap-2">
        <input
          id="single_site"
          type="checkbox"
          checked={draft.single_site || false}
          onChange={(e) => {
            handleFieldChange("single_site", e.target.checked);
          }}
          disabled={readOnly}
          className="w-4 h-4 border border-line"
        />
        <span className="text-xs font-semibold">Single site</span>
        <span className="text-xs text-mut">no need to pick a site on documents</span>
      </label>

      <div className="border-t border-line pt-3">
        <p className="text-xs">
          <span className="font-semibold">Cross-customer benchmark</span>: not
          available
        </p>
      </div>

      {formMessage && <p className="text-xs text-bad">{formMessage}</p>}

      <div className="flex items-center gap-2">
        {readOnly ? (
          <p className="text-xs text-mut">Read only</p>
        ) : (
          <>
            <button
              type="submit"
              disabled={!canSave}
              className={buttonClass("primary")}
            >
              Save
            </button>
            {saved && (
              <span data-testid="saved" className="animate-fade text-xs text-ok">
                Saved
              </span>
            )}
          </>
        )}
      </div>
    </form>
  );
}
