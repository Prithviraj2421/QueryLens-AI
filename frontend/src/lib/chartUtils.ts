import type { ChartSpec } from "../types/api";

export const PALETTE = ["#047857", "#0369a1", "#7c3aed", "#b45309", "#be123c", "#0f766e", "#475569", "#a16207"];

export function toNum(v: unknown): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (typeof v === "string" && v.trim() !== "" && Number.isFinite(Number(v))) return Number(v);
  return null;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Friendly label for ISO month/date strings; any other value is shown verbatim. */
export function formatXLabel(v: unknown): string {
  const s = String(v ?? "");
  let m = /^(\d{4})-(\d{2})$/.exec(s);
  if (m && +m[2] >= 1 && +m[2] <= 12) return `${MONTHS[+m[2] - 1]} ${m[1]}`;
  m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  if (m && +m[2] >= 1 && +m[2] <= 12) return `${+m[3]} ${MONTHS[+m[2] - 1]} ${m[1]}`;
  return s;
}

export function truncateLabel(s: string, max = 24): string {
  return s.length > max ? `${s.slice(0, max - 1)}…` : s;
}

export interface Prepared { rows: Record<string, unknown>[]; keys: string[] }

/**
 * Series keys + rows ready for Recharts. When the spec has a `series` column (long format:
 * x, series, y), rows are pivoted to wide format (one key per series value). Values are taken
 * verbatim from spec.data - nothing is generated.
 */
export function prepare(spec: ChartSpec): Prepared {
  const x = spec.x ?? "";
  if (spec.series && spec.y.length >= 1) {
    const y = spec.y[0];
    const byX = new Map<string, Record<string, unknown>>();
    const keys: string[] = [];
    for (const r of spec.data) {
      const key = String(r[x]);
      const s = String(r[spec.series]);
      if (!keys.includes(s)) keys.push(s);
      const row = byX.get(key) ?? { [x]: r[x] };
      row[s] = toNum(r[y]);
      byX.set(key, row);
    }
    return { rows: [...byX.values()], keys };
  }
  return { rows: spec.data.map((r) => ({ ...r })), keys: spec.y };
}
