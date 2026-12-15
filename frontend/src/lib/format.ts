import type { CellValue, ColumnMeta, YFormat } from "../types/api";

const inr = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const inrCompactFmt = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const num2 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });
const int0 = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });

export const NA = "n/a";

export function isNum(v: unknown): v is number {
  return typeof v === "number" && Number.isFinite(v);
}

/** Full INR with Indian digit grouping: 1234567 -> ₹12,34,567. */
export function formatINR(v: unknown): string {
  if (!isNum(v)) return NA;
  const sign = v < 0 ? "-" : "";
  return `${sign}₹${inr.format(Math.abs(Math.round(v)))}`;
}

/** Compact INR for axis ticks (₹1.5 Cr, ₹12.3 L, ₹45 K). Never used for exact values. */
export function formatINRCompact(v: unknown): string {
  if (!isNum(v)) return NA;
  const a = Math.abs(v);
  const sign = v < 0 ? "-" : "";
  if (a >= 1e7) return `${sign}₹${inrCompactFmt.format(a / 1e7)} Cr`;
  if (a >= 1e5) return `${sign}₹${inrCompactFmt.format(a / 1e5)} L`;
  if (a >= 1e3) return `${sign}₹${inrCompactFmt.format(a / 1e3)} K`;
  return `${sign}₹${inrCompactFmt.format(a)}`;
}

/**
 * Percent formatting. Backend percent columns are expressed in percentage points already
 * (e.g. 12.5 means 12.5%), so no x100 scaling is applied.
 */
export function formatPercent(v: unknown, digits = 1): string {
  if (!isNum(v)) return NA;
  return `${v.toLocaleString("en-IN", { minimumFractionDigits: 0, maximumFractionDigits: digits })}%`;
}

export function formatNumber(v: unknown): string {
  if (!isNum(v)) return NA;
  return num2.format(v);
}

export function formatInteger(v: unknown): string {
  if (!isNum(v)) return NA;
  return int0.format(v);
}

export function formatByYFormat(v: unknown, f: YFormat): string {
  switch (f) {
    case "currency": return formatINR(v);
    case "percent": return formatPercent(v, 2);
    case "integer": return formatInteger(v);
    default: return formatNumber(v);
  }
}

export function formatAxisTick(v: unknown, f: YFormat): string {
  if (f === "currency") return formatINRCompact(v);
  if (f === "percent") return formatPercent(v, 0);
  if (isNum(v) && Math.abs(v) >= 1e5) return new Intl.NumberFormat("en-IN", { notation: "compact" }).format(v);
  return formatByYFormat(v, f);
}

/** Format a table cell according to its ColumnMeta. */
export function formatCell(v: CellValue | undefined, col: ColumnMeta): string {
  if (v === null || v === undefined || v === "") return "—";
  switch (col.type) {
    case "currency": return formatINR(v);
    case "percent": return formatPercent(v, 2);
    case "number": {
      if (!isNum(v)) return String(v);
      return col.unit === "count" || col.unit === "units" || Number.isInteger(v) ? formatInteger(v) : formatNumber(v);
    }
    default: return String(v);
  }
}

export function formatMs(v: number | null | undefined): string {
  if (!isNum(v)) return "—";
  return v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
}

export function formatRate(v: number | null | undefined): string {
  if (!isNum(v)) return "—";
  // Rates may arrive as 0..1 fractions or as 0..100 percentages.
  return `${(v <= 1 ? v * 100 : v).toFixed(1)}%`;
}

export function formatTimestamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" });
}

/** Sentence-case a snake_case identifier for display. */
export function humanize(s: string | null | undefined): string {
  if (!s) return "";
  const t = s.replace(/_/g, " ");
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** Compare two cells for sorting: nulls last, numbers numerically, everything else as text. */
export function compareCells(a: CellValue | undefined, b: CellValue | undefined): number {
  const an = a === null || a === undefined || a === "";
  const bn = b === null || b === undefined || b === "";
  if (an || bn) return an === bn ? 0 : an ? 1 : -1;
  if (typeof a === "number" && typeof b === "number") return a - b;
  return String(a).localeCompare(String(b), "en", { numeric: true, sensitivity: "base" });
}
