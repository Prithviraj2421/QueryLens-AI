import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { AskResponse } from "../types/api";
import { humanize } from "../lib/format";
import { CHECKS_DISCLAIMER, buildChecks, type CheckStatus } from "../lib/checks";

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <section>
      <h4 className="label-xs mb-1">{title}</h4>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-800">{items.map((t, i) => <li key={i}>{t}</li>)}</ul>
    </section>
  );
}

const STYLE: Record<CheckStatus, string> = {
  pass: "border-teal-200 bg-teal-50/60",
  fail: "border-red-300 bg-red-50",
  warn: "border-amber-300 bg-amber-50",
};
const LABEL: Record<CheckStatus, string> = { pass: "Passed", fail: "Failed", warn: "Warning" };

export default function EvidencePanel({ r }: { r: AskResponse }) {
  const e = r.explanation;
  const checks = buildChecks(r);
  return (
    <div className="space-y-5">
      <section aria-label="Interpretation">
        <h4 className="label-xs mb-1">Interpreted as</h4>
        <p className="text-sm font-medium text-slate-900">{r.resolved_question || r.question}</p>
        {r.resolved_question && r.resolved_question !== r.question && <p className="mt-0.5 text-xs text-slate-600">You asked: {r.question}</p>}
      </section>

      <section aria-label="Checks performed">
        <h4 className="label-xs mb-2">Checks performed</h4>
        {checks.length === 0 ? (
          <p className="text-sm text-slate-600">No checks were recorded for this answer.</p>
        ) : (
          <ul className="space-y-1.5">
            {checks.map((c) => (
              <li key={c.id} className={`flex items-start gap-2 rounded-md border px-3 py-2 text-sm ${STYLE[c.status]}`}>
                {c.status === "pass" ? <CheckCircle2 size={16} className="mt-0.5 shrink-0 text-teal-700" aria-label={LABEL.pass} />
                  : c.status === "fail" ? <XCircle size={16} className="mt-0.5 shrink-0 text-red-700" aria-label={LABEL.fail} />
                  : <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-700" aria-label={LABEL.warn} />}
                <div className="min-w-0"><div className="font-medium text-slate-900">{c.title}</div><div className="whitespace-pre-line text-[13px] text-slate-700">{c.detail}</div></div>
              </li>
            ))}
          </ul>
        )}
        <p className="mt-2 flex gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs leading-relaxed text-slate-700">
          <Info size={14} className="mt-0.5 shrink-0 text-slate-500" aria-hidden="true" />{CHECKS_DISCLAIMER}
        </p>
        {e && <p className="mt-2 text-xs text-slate-500">Answer text: {e.narrative_source === "llm_verified" ? "written by the LLM; its numbers were compared with the result rows" : "generated deterministically from the result rows"}.</p>}
      </section>

      {!e ? <p className="text-sm text-slate-600">No written explanation is available for this outcome.</p> : (
        <>
          {e.facts.length > 0 && (
            <section>
              <h4 className="label-xs mb-2">Facts computed from the result</h4>
              <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {e.facts.map((f, i) => (
                  <div key={i} className="rounded-md border border-slate-200 px-3 py-1.5"><dt className="text-xs text-slate-600">{f.label} · {humanize(f.kind)}</dt><dd className="text-sm font-semibold tabular-nums">{f.formatted}</dd></div>
                ))}
              </dl>
            </section>
          )}
          <List title="Interpretation notes" items={e.interpretation} />
          <List title="Assumptions" items={e.assumptions} />
          <List title="Caveats" items={e.caveats} />
          {e.query_explanation && <section><h4 className="label-xs mb-1">What the query does</h4><p className="text-sm text-slate-800">{e.query_explanation}</p></section>}
        </>
      )}
      {r.metrics_used.length > 0 && (
        <section>
          <h4 className="label-xs mb-2">Metric definitions used</h4>
          <ul className="space-y-1.5">{r.metrics_used.map((m) => (
            <li key={m.id} className="rounded-md border border-slate-200 px-3 py-2 text-sm"><span className="font-semibold">{m.name}</span> <span className="text-xs text-slate-500">({m.unit})</span><div className="text-[13px] text-slate-700">{m.definition}</div></li>
          ))}</ul>
        </section>
      )}
    </div>
  );
}
