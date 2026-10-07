import { describe, expect, it } from "vitest";
import { formatMoney, formatNumber, formatPercent, formatPrice } from "./format";

describe("format (#620): grouping and suffixes over API Decimal strings, never rounding", () => {
  it("money groups digits and shows the currency minor unit", () => {
    expect(formatMoney("5432.040000", "USD")).toBe("5,432.04 USD");
    expect(formatMoney("1632", "USD")).toBe("1,632.00 USD");
    expect(formatMoney("0", "USD")).toBe("0.00 USD");
    expect(formatMoney("120000.000000", "JPY")).toBe("120,000 JPY");
    expect(formatMoney("-3.5", "EUR")).toBe("-3.50 EUR");
    expect(formatMoney("56736.75")).toBe("56,736.75");
    expect(formatMoney(null, "USD")).toBe("not available");
  });

  it("prices show three places without storage zeroes", () => {
    expect(formatPrice("0.520000")).toBe("0.520");
    expect(formatPrice("0.455000")).toBe("0.455");
    expect(formatPrice("48.000000")).toBe("48.000");
    expect(formatPrice("0.52")).toBe("0.520");
    expect(formatPrice("1200.5")).toBe("1,200.500");
    expect(formatPrice(null)).toBe("not available");
  });

  it("never rounds: extra places from the API are shown, not cut", () => {
    expect(formatPrice("0.4883")).toBe("0.4883");
    expect(formatMoney("1.235", "USD")).toBe("1.235 USD");
  });

  it("quantities drop storage zeroes and group", () => {
    expect(formatNumber("9600.000000")).toBe("9,600");
    expect(formatNumber("120000.000000")).toBe("120,000");
    expect(formatNumber("2.500000")).toBe("2.5");
    expect(formatNumber("1000")).toBe("1,000");
  });

  it("ratios show as percent by moving the decimal point", () => {
    expect(formatPercent("0.03")).toBe("3%");
    expect(formatPercent("0.2000")).toBe("20%");
    expect(formatPercent("0.068")).toBe("6.8%");
    expect(formatPercent("1")).toBe("100%");
    expect(formatPercent("0")).toBe("0%");
    expect(formatPercent("0.0005")).toBe("0.05%");
  });
});
