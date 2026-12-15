import { CheckCircle2, XCircle } from "lucide-react";
import type { AskResponse } from "../types/api";
import { humanize } from "../lib/format";

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <section>
      <h4 className="label-xs mb-1">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-800">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </section>
  );
}

export default function EvidencePanel({ r }: { r: AskResponse }) {
  const e = r.explanation;
  if (!e) return <p className="text-sm text-slate-600">No explanation is available for this outcome.</p>;
  return (
    <div className="space-y-5">
      <section>
        <h4 className="label-xs mb-2">Verification checks</h4>
        {e.verifications.length === 0 ? (
          <p className="text-sm text-slate-600">No verification checks were run for this answer.</p>
        ) : (
          <ul className="space-y-2">
            {e.verifications.map((v) => (
              <li key={v.name} className={`flex items-start gap-2 rounded-md border px-3 py-2 text-sm ${v.passed ? "border-emerald-200 bg-emerald-50" : "border-red-300 bg-red-50"}`}>
                {v.passed ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-emerald-700" aria-label="Passed" /> : <XCircle size={16} className="mt-0.5 shrink-0 text-red-700" aria-label="Failed" />}
                <div><div className="font-medium text-slate-900">{v.name} <span className="text-xs font-normal text-slate-600">({v.passed ? "passed" : "failed"})</span></div><div className="text-slate-700">{v.detail}</div></div>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 text-xs text-slate-500">Narrative source: {e.narrative_source === "llm_verified" ? "LLM wording, numbers verified against the result" : "deterministic (generated from result rows)"}</p>
      </section>
      {e.facts.length > 0 && (
        <section>
          <h4 className="label-xs mb-2">Facts computed from the result</h4>
          <dl className="grid gap-2 sm:grid-cols-2">
            {e.facts.map((f, i) => (
              <div key={i} className="rounded-md border border-slate-200 px-3 py-2"><dt className="text-xs text-slate-600">{f.label} · {humanize(f.kind)}</dt><dd className="text-sm font-semibold tabular-nums">{f.formatted}</dd></div>
            ))}
          </dl>
        </section>
      )}
      <List title="Interpretation" items={e.interpretation} />
      <List title="Assumptions" items={e.assumptions} />
      <List title="Caveats" items={e.caveats} />
      {e.query_explanation && <section><h4 className="label-xs mb-1">What the query does</h4><p className="text-sm text-slate-800">{e.query_explanation}</p></section>}
      {r.metrics_used.length > 0 && (
        <section>
          <h4 className="label-xs mb-2">Metric definitions used</h4>
          <ul className="space-y-2">{r.metrics_used.map((m) => (
            <li key={m.id} className="rounded-md border border-slate-200 px-3 py-2 text-sm"><span className="font-semibold">{m.name}</span> <span className="text-xs text-slate-500">({m.unit})</span><div className="text-slate-700">{m.definition}</div></li>
          ))}</ul>
        </section>
      )}
    </div>
  );
}
