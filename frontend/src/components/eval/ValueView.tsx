import { isNum } from "../../lib/format";

/** Render an arbitrary expected/actual value: arrays of rows become a mini table, everything else JSON text. Never throws. */
export default function ValueView({ value }: { value: unknown }) {
  if (value === undefined || value === null) return <span className="text-slate-500">—</span>;
  if (Array.isArray(value) && value.length > 0 && value.every((r) => Array.isArray(r) || (r && typeof r === "object"))) {
    const rows = value.slice(0, 20) as unknown[];
    const objRows = rows.every((r) => !Array.isArray(r));
    const header = objRows ? Object.keys(rows[0] as Record<string, unknown>) : null;
    return (
      <div className="overflow-auto rounded border border-slate-200">
        <table className="w-full border-collapse text-xs">
          {header && <thead><tr>{header.map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>}
          <tbody>{rows.map((r, i) => {
            const cells = header ? header.map((h) => (r as Record<string, unknown>)[h]) : (r as unknown[]);
            return <tr key={i}>{cells.map((c, j) => <td key={j} className="td whitespace-nowrap py-1">{isNum(c) ? c.toLocaleString("en-IN") : c === null ? "—" : String(c)}</td>)}</tr>;
          })}</tbody>
        </table>
        {value.length > 20 && <p className="px-2 py-1 text-xs text-slate-500">Showing 20 of {value.length} rows</p>}
      </div>
    );
  }
  const text = typeof value === "string" ? value : JSON.stringify(value, null, 1);
  return <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded border border-slate-200 bg-slate-50 p-2 font-mono text-xs">{text}</pre>;
}
