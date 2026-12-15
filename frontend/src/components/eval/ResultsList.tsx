import { useMemo, useState } from "react";
import { CheckCircle2, ChevronDown, ChevronRight, XCircle } from "lucide-react";
import type { EvalResult } from "../../types/api";
import { Badge } from "../StatusBadge";
import SqlViewer from "../SqlViewer";
import ValueView from "./ValueView";
import { formatMs, humanize } from "../../lib/format";

type Filter = "all" | "passed" | "failed";

function Row({ r }: { r: EvalResult }) {
  const [open, setOpen] = useState(false);
  const ok = r.passed === true;
  return (
    <li className="border-b border-slate-100 last:border-0">
      <button className="flex w-full items-start gap-2 px-3 py-2.5 text-left hover:bg-slate-50" onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? <ChevronDown size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> : <ChevronRight size={16} className="mt-0.5 shrink-0" aria-hidden="true" />}
        {r.passed === undefined ? <span className="mt-0.5 text-xs text-slate-500">?</span> : ok ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-700" aria-label="Passed" /> : <XCircle size={16} className="mt-0.5 shrink-0 text-red-700" aria-label="Failed" />}
        <span className="min-w-0 flex-1 text-sm text-slate-900">{r.question ?? r.id ?? "(unnamed test)"}</span>
        {r.category && <Badge>{humanize(r.category)}</Badge>}
        {r.latency_ms != null && <span className="hidden text-xs tabular-nums text-slate-500 sm:inline">{formatMs(r.latency_ms)}</span>}
      </button>
      {open && (
        <div className="space-y-3 bg-slate-50 px-4 py-3">
          {r.id && <p className="text-xs text-slate-600">Test id: {r.id}</p>}
          {r.failure_category && <p className="text-sm"><span className="font-semibold">Failure category:</span> <Badge tone="red">{r.failure_category}</Badge></p>}
          {r.notes && <p className="text-sm text-slate-700">{r.notes}</p>}
          <div className="grid gap-3 md:grid-cols-2">
            <div><h4 className="label-xs mb-1">Expected</h4><ValueView value={r.expected} /></div>
            <div><h4 className="label-xs mb-1">Actual</h4><ValueView value={r.actual} /></div>
          </div>
          {r.sql && <SqlViewer sql={r.sql} />}
        </div>
      )}
    </li>
  );
}

export default function ResultsList({ results }: { results: EvalResult[] }) {
  const [f, setF] = useState<Filter>("all");
  const shown = useMemo(() => results.filter((r) => (f === "all" ? true : f === "passed" ? r.passed === true : r.passed === false)), [results, f]);
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold">All tests ({results.length})</h2>
        <div role="group" aria-label="Filter tests" className="flex gap-1.5">
          {(["all", "passed", "failed"] as Filter[]).map((x) => (
            <button key={x} onClick={() => setF(x)} aria-pressed={f === x} className={`badge px-3 py-1 ${f === x ? "border-accent-700 bg-accent-700 text-white" : "border-slate-300 bg-white text-slate-800"}`}>{humanize(x)}</button>
          ))}
        </div>
      </div>
      <ul className="card" aria-label="Test results">
        {shown.length === 0 ? <li className="p-4 text-sm text-slate-600">No tests match this filter.</li> : shown.map((r, i) => <Row key={r.id ?? i} r={r} />)}
      </ul>
    </section>
  );
}
