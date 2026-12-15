import { useEffect, useState } from "react";
import { Key, Link2 } from "lucide-react";
import type { Relationship, SchemaPreview, SchemaTable } from "../../types/api";
import { api } from "../../services/api";
import { toApiError } from "../../services/errors";
import { Badge } from "../StatusBadge";
import Tabs from "../Tabs";
import { ErrorBanner, Spinner } from "../PageHeader";
import { formatInteger } from "../../lib/format";

function Preview({ name }: { name: string }) {
  const [data, setData] = useState<SchemaPreview | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setData(null); setErr(null);
    api.preview(name).then((d) => live && setData(d)).catch((e) => live && setErr(toApiError(e).message));
    return () => { live = false; };
  }, [name]);
  if (err) return <ErrorBanner message={err} />;
  if (!data) return <Spinner label="Loading preview" />;
  return (
    <div className="overflow-auto rounded-md border border-slate-200">
      <table className="w-full border-collapse"><thead><tr>{data.columns.map((c) => <th key={c} className="th">{c}</th>)}</tr></thead>
        <tbody>{data.rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="td-dense whitespace-nowrap">{v === null ? "—" : String(v)}</td>)}</tr>)}</tbody></table>
      <p className="border-t border-slate-100 px-3 py-1.5 text-xs text-slate-500">First {data.rows.length} rows (read-only preview)</p>
    </div>
  );
}

function KeyFacts({ table, relationships }: { table: SchemaTable; relationships: Relationship[] }) {
  const pk = table.columns.filter((c) => c.pk).map((c) => c.name);
  const fks = table.columns.filter((c) => c.fk).map((c) => `${c.name} \u2192 ${c.fk!.table}.${c.fk!.column}`);
  const refBy = relationships.filter((r) => r.to_table === table.name).map((r) => `${r.from_table}.${r.from_column}`);
  const facts: [string, string][] = [
    ["Grain", table.grain ?? "not documented"],
    ["Primary key", pk.length ? pk.join(", ") : table.kind === "view" ? "none (view)" : "none"],
    ["Foreign keys", fks.length ? fks.join("; ") : "none"],
    ["Referenced by", refBy.length ? refBy.join("; ") : "none"],
  ];
  return (
    <dl className="grid gap-x-6 gap-y-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2.5 sm:grid-cols-2">
      {facts.map(([k, v]) => <div key={k} className="min-w-0"><dt className="label-xs">{k}</dt><dd className="break-words text-[13px] text-slate-800">{v}</dd></div>)}
    </dl>
  );
}

export default function TableDetail({ table, query, relationships = [] }: { table: SchemaTable; query: string; relationships?: Relationship[] }) {
  const q = query.trim().toLowerCase();
  // If the table name itself matched, show all columns; otherwise narrow to matching columns.
  const cols = q && !table.name.toLowerCase().includes(q) ? table.columns.filter((c) => c.name.toLowerCase().includes(q) || (c.description ?? "").toLowerCase().includes(q)) : table.columns;
  return (
    <div className="card card-pad space-y-3">
      <div>
        <div className="flex flex-wrap items-center gap-2"><h2 className="font-mono text-base font-semibold">{table.name}</h2><Badge tone={table.kind === "view" ? "blue" : "slate"}>{table.kind}</Badge>
          {table.row_count != null && <Badge>{formatInteger(table.row_count)} rows</Badge>}</div>
        {table.description && <p className="mt-1 text-[13px] leading-relaxed text-slate-700">{table.description}</p>}
      </div>
      <KeyFacts table={table} relationships={relationships} />
      <Tabs key={table.name} tabs={[
        { id: "cols", label: `Columns (${cols.length})`, content: (
          <div className="overflow-auto rounded-md border border-slate-200">
            <table className="w-full border-collapse"><thead><tr>{["Column", "Type", "Keys", "Description", "Sample values"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
              <tbody>{cols.map((c) => (
                <tr key={c.name}>
                  <td className="td-dense font-mono font-medium">{c.name}</td>
                  <td className="td-dense font-mono text-xs text-slate-600">{c.type}</td>
                  <td className="td-dense whitespace-nowrap">
                    {c.pk && <span className="mr-1 inline-flex items-center gap-1 text-xs font-semibold text-amber-800"><Key size={12} aria-hidden="true" />PK</span>}
                    {c.fk && <span className="inline-flex items-center gap-1 text-xs font-semibold text-sky-800"><Link2 size={12} aria-hidden="true" />{c.fk.table}.{c.fk.column}</span>}
                  </td>
                  <td className="td-dense min-w-[180px] text-slate-700">{c.description ?? "—"}</td>
                  <td className="td-dense min-w-[140px] text-xs text-slate-600">{c.sample_values?.length ? c.sample_values.join(", ") : "—"}</td>
                </tr>))}</tbody></table>
          </div>) },
        { id: "preview", label: "Data preview", content: <Preview name={table.name} /> },
      ]} />
    </div>
  );
}
