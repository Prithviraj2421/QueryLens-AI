import { describe, expect, it } from "vitest";
import { compareCells, formatCell, formatINR, formatINRCompact, formatPercent, formatNumber, formatRate, humanize } from "./format";

describe("format", () => {
  it("groups INR with Indian digit grouping", () => {
    expect(formatINR(1234567)).toBe("₹12,34,567");
    expect(formatINR(999)).toBe("₹999");
    expect(formatINR(-1500000)).toBe("-₹15,00,000");
  });
  it("shows n/a for missing or non-finite numbers instead of NaN", () => {
    expect(formatINR(null)).toBe("n/a");
    expect(formatINR(NaN)).toBe("n/a");
    expect(formatPercent(undefined)).toBe("n/a");
    expect(formatNumber("x")).toBe("n/a");
  });
  it("formats percent values already expressed in percentage points", () => {
    expect(formatPercent(12.5)).toBe("12.5%");
    expect(formatPercent(40)).toBe("40%");
  });
  it("uses lakh/crore for compact axis ticks only", () => {
    expect(formatINRCompact(15000000)).toBe("₹1.5 Cr");
    expect(formatINRCompact(250000)).toBe("₹2.5 L");
    expect(formatINRCompact(4500)).toBe("₹4.5 K");
  });
  it("formats cells by ColumnMeta type", () => {
    expect(formatCell(1234567, { name: "a", label: "A", type: "currency", unit: "INR" })).toBe("₹12,34,567");
    expect(formatCell(7.25, { name: "a", label: "A", type: "percent", unit: "%" })).toBe("7.25%");
    expect(formatCell(null, { name: "a", label: "A", type: "text", unit: null })).toBe("—");
    expect(formatCell(1200, { name: "a", label: "A", type: "number", unit: "units" })).toBe("1,200");
  });
  it("sorts nulls last and numbers numerically", () => {
    expect(compareCells(2, 10)).toBeLessThan(0);
    expect(compareCells(null, 1)).toBeGreaterThan(0);
    expect(compareCells("b", "a")).toBeGreaterThan(0);
  });
  it("formats rates given as fraction or percentage and humanizes ids", () => {
    expect(formatRate(0.875)).toBe("87.5%");
    expect(formatRate(92)).toBe("92.0%");
    expect(humanize("clarification_required")).toBe("Clarification required");
  });
});
