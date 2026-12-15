import { useEffect, useState } from "react";
import { FlaskConical } from "lucide-react";
import type { EvaluationData } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import ResultsList from "../components/eval/ResultsList";
import { Accuracy, FailureAnalysis, Limitations, Metrics, ModeBanner, SecurityTable, modeLabel } from "../components/eval/EvalSections";

export { modeLabel };

export default function EvaluationPage() {
  const [data, setData] = useState<EvaluationData | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => { setErr(null); api.evaluation().then(setData).catch((e) => setErr(toApiError(e).message)); };
  useEffect(load, []);

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 md:px-6">
      <PageHeader title="Evaluation Lab" subtitle="Results of one saved benchmark run. QueryLens never runs the benchmark from this page." />
      {err && <ErrorBanner message={err} onRetry={load} />}
      {!data && !err && <Spinner label="Loading saved results" />}
      {data && <EvaluationView data={data} />}
    </div>
  );
}

export function EvaluationView({ data }: { data: EvaluationData }) {
  if (data.available === false) {
    return (
      <EmptyState icon={<FlaskConical size={28} />} title="Benchmark has not been executed">
        <p>No saved results exist yet. Run the benchmark from the project root, then reload this page:</p>
        <pre className="mx-auto mt-2 w-fit max-w-full overflow-x-auto rounded bg-slate-900 px-3 py-2 text-left font-mono text-xs text-slate-100">python evaluation/run_benchmark.py --mode demo --holdout --security{"\n"}python evaluation/run_benchmark.py --mode live --holdout --security --delay 6</pre>
        <p className="mt-2 text-xs text-slate-600">Demo mode runs the rule-based planner (not an LLM). Live mode needs an LLM API key.</p>
      </EmptyState>
    );
  }
  return (
    <div className="space-y-5">
      <ModeBanner data={data} />
      <Metrics data={data} />
      <Accuracy data={data} />
      <FailureAnalysis data={data} />
      <SecurityTable items={data.security ?? []} />
      <ResultsList results={data.results ?? []} />
      <Limitations data={data} />
    </div>
  );
}
