import { useEffect, useMemo, useState } from "react";
import { Search, Table2, Eye } from "lucide-react";
import type { SchemaExplorer } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import TableDetail from "../components/schema/TableDetail";
import RelationshipGraph from "../components/schema/RelationshipGraph";
import MetricsPanel from "../components/schema/MetricsPanel";
import Tabs from "../components/Tabs";

export default function SchemaPage() {
  const [schema, setSchema] = useState<SchemaExplorer | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [selected, setSelected] = useState<string | null>(null);

  const load = () => { setErr(null); api.schema().then((s) => { setSchema(s); setSelected((cur) => cur ?? s.tables[0]?.name ?? null); }).catch((e) => setErr(toApiError(e).message)); };
  useEffect(load, []);

  const filtered = useMemo(() => {
    const t = schema?.tables ?? [];
    const s = q.trim().toLowerCase();
    if (!s) return t;
    return t.filter((x) => x.name.toLowerCase().includes(s) || x.columns.some((c) => c.name.toLowerCase().includes(s)));
  }, [schema, q]);
  const current = schema?.tables.find((t) => t.name === selected) ?? null;

  const explorer = !schema ? null : (
    <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <div className="space-y-3">
        <div className="relative">
          <Search size={16} className="pointer-events-none absolute left-3 top-2.5 text-slate-500" aria-hidden="true" />
          <label htmlFor="schema-search" className="sr-only">Search tables and columns</label>
          <input id="schema-search" className="input pl-9" placeholder="Search tables and columns" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <ul className="card max-h-[60vh] divide-y divide-slate-100 overflow-auto" aria-label="Tables and views">
          {filtered.length === 0 && <li className="p-4 text-sm text-slate-600">No tables or columns match “{q}”.</li>}
          {filtered.map((t) => {
            const hits = q ? t.columns.filter((c) => c.name.toLowerCase().includes(q.trim().toLowerCase())) : [];
            return (
              <li key={t.name}>
                <button onClick={() => setSelected(t.name)} aria-current={t.name === selected} className={`flex w-full flex-col items-start gap-0.5 px-3 py-2 text-left ${t.name === selected ? "bg-accent-50" : "hover:bg-slate-50"}`}>
                  <span className="flex items-center gap-2 text-sm font-medium">{t.kind === "view" ? <Eye size={14} aria-hidden="true" /> : <Table2 size={14} aria-hidden="true" />}{t.name}</span>
                  <span className="text-xs text-slate-600">{t.kind === "view" ? "approved view" : "table"} · {t.columns.length} columns{t.row_count != null ? ` · ${t.row_count.toLocaleString("en-IN")} rows` : ""}</span>
                  {hits.length > 0 && <span className="text-xs text-accent-800">matches: {hits.slice(0, 4).map((c) => c.name).join(", ")}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      </div>
      <div className="min-w-0 space-y-4">
        {current ? <TableDetail table={current} query={q} relationships={schema?.relationships ?? []} /> : <EmptyState title="Select a table">Pick a table or view to see its columns and a data preview.</EmptyState>}
      </div>
    </div>
  );

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 md:px-6">
      <PageHeader title="Schema Explorer" subtitle={schema ? `Dataset ${schema.dataset_version ?? ""}. Live structure read from the database: ${schema.tables.length} tables and views.` : "Tables, columns, relationships and metric definitions."} />
      {err && <ErrorBanner message={err} onRetry={load} />}
      {!schema && !err && <Spinner label="Loading schema" />}
      {schema && (
        <Tabs tabs={[
          { id: "tables", label: "Tables & views", content: explorer },
          { id: "rel", label: `Relationships (${schema.relationships.length})`, content: (
            <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
              <RelationshipGraph tables={schema.tables} relationships={schema.relationships} selected={selected} onSelect={setSelected} />
              <ul className="card divide-y divide-slate-100 text-sm" aria-label="Relationships">
                {schema.relationships.map((r, i) => <li key={i} className="px-3 py-2 font-mono text-xs"><span className="font-semibold">{r.from_table}.{r.from_column}</span> → {r.to_table}.{r.to_column}</li>)}
              </ul>
            </div>) },
          { id: "metrics", label: "Metrics", content: <MetricsPanel /> },
        ]} />
      )}
    </div>
  );
}
