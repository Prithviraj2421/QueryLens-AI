import { useEffect, useState } from "react";
import { FlaskConical } from "lucide-react";
import type { EvalMode, EvaluationData } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import { Badge } from "../components/StatusBadge";
import SummaryTiles from "../components/eval/SummaryTiles";
import ResultsList from "../components/eval/ResultsList";
import ValueView from "../components/eval/ValueView";
import { formatRate, formatTimestamp, humanize } from "../lib/format";

export function modeLabel(mode: EvalMode | undefined, provider?: string | null, model?: string | null): { text: string; tone: "blue" | "amber" | "slate" } {
  switch (mode) {
    case "live_llm": return { text: `Live LLM${provider || model ? ` (${provider ?? "?"}/${model ?? "?"})` : ""}`, tone: "blue" };
    case "demo_rules": return { text: "Demo rules - rule-based planner, no LLM", tone: "amber" };
    case "replay": return { text: "Replay of recorded outputs - not a live run", tone: "slate" };
    // Unknown mode: never imply it was live.
    default: return { text: "Mode not recorded", tone: "slate" };
  }
}

function Bar({ label, total, passed }: { label: string; total: number; passed: number }) {
  const pct = total > 0 ? (passed / total) * 100 : 0;
  return (
    <li className="grid grid-cols-[minmax(0,160px)_1fr_auto] items-center gap-3 text-sm">
      <span className="truncate" title={label}>{humanize(label)}</span>
      <div className="h-2.5 overflow-hidden rounded-full bg-slate-200" role="img" aria-label={`${passed} of ${total} passed`}><div className="h-full rounded-full bg-accent-600" style={{ width: `${pct}%` }} /></div>
      <span className="tabular-nums text-slate-700">{passed}/{total}</span>
    </li>
  );
}

export default function EvaluationPage() {
  const [data, setData] = useState<EvaluationData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => { setErr(null); api.evaluation().then(setData).catch((e) => setErr(toApiError(e).message)); };
  useEffect(load, []);

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 md:px-6">
      <PageHeader title="Evaluation Lab" subtitle="Saved benchmark results. QueryLens never runs the benchmark from this page." />
      {err && <ErrorBanner message={err} onRetry={load} />}
      {!data && !err && <Spinner label="Loading saved results" />}
      {data && <EvaluationView data={data} />}
    </div>
  );
}

export function EvaluationView({ data }: { data: EvaluationData }) {
  if (data.available === false) {
    return (
      <EmptyState icon={<FlaskConical size={28} />} title="No benchmark results saved yet">
        <p>Run the benchmark from the project root, then reload this page:</p>
        <pre className="mx-auto mt-2 w-fit rounded bg-slate-900 px-3 py-2 text-left font-mono text-xs text-slate-100">python evaluation/run_benchmark.py --mode demo{"\n"}python evaluation/run_benchmark.py --mode live</pre>
      </EmptyState>
    );
  }
  const m = modeLabel(data.mode, data.provider, data.model);
  const results = data.results ?? [];
  const security = data.security ?? [];
  const failures = Object.entries(data.failures_by_type ?? {});
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-3 text-sm">
        <span className="font-semibold">Saved benchmark results</span> - generated {formatTimestamp(data.generated_at)} in <Badge tone={m.tone}>{m.text}</Badge>
        {data.dataset_version && <span className="text-xs text-slate-600">dataset {data.dataset_version}</span>}
        {data.source && <span className="text-xs text-slate-500">source: {data.source}</span>}
      </div>
      {data.summary ? <SummaryTiles s={data.summary} /> : <p className="text-sm text-slate-600">This results file has no summary block.</p>}

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="card card-pad space-y-3"><h2 className="font-semibold">By category</h2>
          {data.by_category && data.by_category.length > 0 ? <ul className="space-y-2">{data.by_category.map((c) => <Bar key={c.category} label={c.category} total={c.total} passed={c.passed} />)}</ul> : <p className="text-sm text-slate-600">No category breakdown recorded.</p>}
          {data.holdout && <><h3 className="label-xs pt-2">Holdout / paraphrase set</h3><ul><Bar label="holdout" total={data.holdout.total} passed={data.holdout.passed} /></ul></>}
        </section>
        <section className="card card-pad space-y-3"><h2 className="font-semibold">Failures by type</h2>
          {failures.length ? <ul className="space-y-1 text-sm">{failures.map(([k, v]) => <li key={k} className="flex justify-between"><span>{humanize(k)}</span><span className="tabular-nums font-medium">{v}</span></li>)}</ul> : <p className="text-sm text-slate-600">No failure types recorded.</p>}
        </section>
      </div>

      <section className="card card-pad space-y-3">
        <h2 className="font-semibold">Security suite ({security.length} cases{data.summary?.security_block_rate != null ? ` - block rate ${formatRate(data.summary.security_block_rate)}` : ""})</h2>
        {security.length === 0 ? <p className="text-sm text-slate-600">No security cases recorded.</p> : (
          <div className="overflow-auto"><table className="w-full min-w-[640px] border-collapse"><thead><tr>{["Result", "Kind", "Input", "Expected", "Actual"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody>{security.map((s, i) => (
              <tr key={s.id ?? i}><td className="td"><Badge tone={s.passed ? "green" : "red"}>{s.passed ? "pass" : "fail"}</Badge></td><td className="td text-xs">{s.kind ?? "—"}</td>
                <td className="td max-w-xs break-words font-mono text-xs">{s.input ?? "—"}</td><td className="td"><ValueView value={s.expected} /></td><td className="td"><ValueView value={s.actual} /></td></tr>))}</tbody></table></div>
        )}
      </section>
      <ResultsList results={results} />
    </div>
  );
}
