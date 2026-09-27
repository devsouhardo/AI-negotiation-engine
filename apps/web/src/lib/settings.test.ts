import { describe, expect, it } from "vitest";
import { validateSettings, settingsDiff, type SettingsDraft } from "./settings";

const seed: SettingsDraft = {
  base_currency: "USD",
  region: "us",
  timezone: "UTC",
  retention_days: 365,
  tax_default: "exclusive",
  digest_enabled: true,
  autonomy_level: 1,
  won_definition: "Supplier-written confirmation",
  single_site: true,
};

describe("settings", () => {
  it("validateSettings flags lowercase or two-letter currency", () => {
    const lowercase = validateSettings({ ...seed, base_currency: "usd" });
    expect(lowercase).toHaveProperty("base_currency");

    const twoLetter = validateSettings({ ...seed, base_currency: "US" });
    expect(twoLetter).toHaveProperty("base_currency");
  });

  it("validateSettings flags retention below 30 and non-integer", () => {
    const below30 = validateSettings({ ...seed, retention_days: 29 });
    expect(below30).toHaveProperty("retention_days");

    const nonInteger = validateSettings({ ...seed, retention_days: 30.5 });
    expect(nonInteger).toHaveProperty("retention_days");
  });

  it("validateSettings accepts the seed values", () => {
    const result = validateSettings(seed);
    expect(result).toEqual({});
  });

  it("validateSettings flags an empty timezone", () => {
    const empty = validateSettings({ ...seed, timezone: "" });
    expect(empty).toHaveProperty("timezone");

    const blank = validateSettings({ ...seed, timezone: "   " });
    expect(blank).toHaveProperty("timezone");
  });

  it("settingsDiff returns only changed keys", () => {
    const changed = { ...seed, retention_days: 180, digest_enabled: false };
    const result = settingsDiff(seed, changed);
    expect(result).toEqual({ retention_days: 180, digest_enabled: false });

    const unchanged = settingsDiff(seed, seed);
    expect(unchanged).toEqual({});
  });
});
