import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown, Download } from "lucide-react";
import type { ResultTable as Table } from "../types/api";
import { compareCells, formatCell } from "../lib/format";
import { downloadCsv } from "../lib/csv";

interface Props { table: Table; exportName?: string; maxHeight?: number }

export default function ResultTable({ table, exportName = "querylens-result", maxHeight = 420 }: Props) {
  const [sort, setSort] = useState<{ col: number; dir: "asc" | "desc" } | null>(null);

  const rows = useMemo(() => {
    if (!sort) return table.rows;
    const sign = sort.dir === "asc" ? 1 : -1;
    // Copy before sorting: never mutate the response held in the store.
    return [...table.rows].sort((a, b) => sign * compareCells(a[sort.col], b[sort.col]));
  }, [table.rows, sort]);

  const toggle = (i: number) =>
    setSort((s) => (s?.col !== i ? { col: i, dir: "asc" } : s.dir === "asc" ? { col: i, dir: "desc" } : null));

  return (
    <div>
      {table.truncated && (
        <div role="alert" className="mb-3 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900">
          Result truncated: showing the first {table.rows.length.toLocaleString("en-IN")} rows (row limit {table.row_limit.toLocaleString("en-IN")}). More rows exist than are displayed or exported.
        </div>
      )}
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-xs text-slate-600">{table.rows.length.toLocaleString("en-IN")} row{table.rows.length === 1 ? "" : "s"}</span>
        <button className="btn btn-sm" onClick={() => downloadCsv(table, exportName)} disabled={table.rows.length === 0}>
          <Download size={14} aria-hidden="true" /> Export CSV
        </button>
      </div>
      <div className="overflow-auto rounded-md border border-slate-200" style={{ maxHeight }}>
        <table className="w-full border-collapse">
          <thead className="sticky top-0 z-10">
            <tr>
              {table.columns.map((c, i) => {
                const active = sort?.col === i;
                const numeric = c.type === "number" || c.type === "currency" || c.type === "percent";
                return (
                  <th key={c.name} className={`th ${numeric ? "text-right" : ""}`} aria-sort={active ? (sort!.dir === "asc" ? "ascending" : "descending") : "none"}>
                    <button className="inline-flex items-center gap-1 uppercase tracking-wide hover:text-slate-900" onClick={() => toggle(i)} aria-label={`Sort by ${c.label}`}>
                      {c.label}
                      {active ? (sort!.dir === "asc" ? <ArrowUp size={12} /> : <ArrowDown size={12} />) : <ChevronsUpDown size={12} className="opacity-40" />}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && <tr><td className="td text-slate-600" colSpan={Math.max(1, table.columns.length)}>No rows returned.</td></tr>}
            {rows.map((r, ri) => (
              <tr key={ri} className="hover:bg-slate-50">
                {table.columns.map((c, ci) => {
                  const numeric = c.type === "number" || c.type === "currency" || c.type === "percent";
                  return <td key={c.name} className={`td ${numeric ? "text-right tabular-nums" : ""}`}>{formatCell(r[ci], c)}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
