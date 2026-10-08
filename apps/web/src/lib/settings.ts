import type { components } from "@/api/types";

export type Settings = components["schemas"]["TenantSettingsRead"];

export const DRAFT_FIELDS = [
  "base_currency",
  "region",
  "timezone",
  "retention_days",
  "tax_default",
  "digest_enabled",
  "autonomy_level",
  "won_definition",
  "single_site",
] as const;

export type DraftField = (typeof DRAFT_FIELDS)[number];
export type SettingsDraft = Pick<Settings, DraftField>;
export const RETENTION_MAX_DAYS = 36_500;
export const WON_DEFINITION_MAX_LENGTH = 2_000;

export type FieldMessages = Partial<Record<DraftField, string>>;

export function toDraft(settings: Settings): SettingsDraft {
  const draft: Record<string, unknown> = {};
  DRAFT_FIELDS.forEach((field) => {
    draft[field] = settings[field as keyof Settings];
  });
  return draft as SettingsDraft;
}

export function validateSettings(draft: SettingsDraft): FieldMessages {
  const messages: FieldMessages = {};

  if (!draft.base_currency || !/^[A-Z]{3}$/.test(draft.base_currency)) {
    messages.base_currency = "Use a three letter ISO code in uppercase.";
  }

  if (!draft.timezone || draft.timezone.trim() === "") {
    messages.timezone = "Choose a timezone.";
  }

  if (
    !Number.isInteger(draft.retention_days) ||
    draft.retention_days < 30 ||
    draft.retention_days > RETENTION_MAX_DAYS
  ) {
    messages.retention_days = `Retention must be a whole number between 30 and ${String(RETENTION_MAX_DAYS)} days.`;
  }

  const won = draft.won_definition.trim();
  if (won.length === 0 || won.length > WON_DEFINITION_MAX_LENGTH) {
    messages.won_definition = `Won definition must be 1 to ${String(WON_DEFINITION_MAX_LENGTH)} characters.`;
  }

  if (
    !Number.isInteger(draft.autonomy_level) ||
    draft.autonomy_level < 0 ||
    draft.autonomy_level > 2
  ) {
    messages.autonomy_level = "Autonomy must be 0, 1 or 2.";
  }

  return messages;
}

export function settingsDiff(
  saved: SettingsDraft,
  draft: SettingsDraft,
): Partial<SettingsDraft> {
  const diff: Record<DraftField, unknown> = {} as Record<DraftField, unknown>;

  DRAFT_FIELDS.forEach((field) => {
    if (saved[field] !== draft[field]) {
      diff[field] = draft[field];
    }
  });

  return diff as Partial<SettingsDraft>;
}
