import type { CellValue, ResultTable } from "../types/api";

/** RFC 4180 escaping, plus neutralisation of spreadsheet formula injection (=,+,-,@ prefixes on text). */
export function escapeCsv(v: CellValue | undefined): string {
  if (v === null || v === undefined) return "";
  let s = String(v);
  if (typeof v === "string" && /^[=+@]/.test(s)) s = `'${s}`;
  return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/**
 * Build CSV text from a result table. When the server truncated the result, a leading comment
 * line discloses that the file contains only the first `row_limit` rows.
 */
export function tableToCsv(table: ResultTable): string {
  const lines: string[] = [];
  if (table.truncated) {
    lines.push(escapeCsv(`# NOTE: result truncated - only the first ${table.rows.length} rows (limit ${table.row_limit}) are included`));
  }
  lines.push(table.columns.map((c) => escapeCsv(c.label || c.name)).join(","));
  for (const r of table.rows) lines.push(r.map(escapeCsv).join(","));
  return lines.join("\r\n") + "\r\n";
}

export function csvFilename(base: string, truncated: boolean): string {
  const slug = base.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 48) || "querylens";
  return `${slug}${truncated ? "-truncated" : ""}.csv`;
}

/** Trigger a real browser download of the CSV via a Blob. */
export function downloadCsv(table: ResultTable, base: string): void {
  // BOM so Excel reads UTF-8 (₹) correctly.
  const blob = new Blob(["﻿", tableToCsv(table)], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = csvFilename(base, table.truncated);
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
