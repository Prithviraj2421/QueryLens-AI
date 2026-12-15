import { useEffect, useState } from "react";
import type { MetricsResponse } from "../../types/api";
import { api } from "../../services/api";
import { toApiError } from "../../services/errors";
import { ErrorBanner, Spinner } from "../PageHeader";
import { Badge } from "../StatusBadge";
import { humanize } from "../../lib/format";

export default function MetricsPanel() {
  const [data, setData] = useState<MetricsResponse | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const load = () => { setErr(null); api.metrics().then(setData).catch((e) => setErr(toApiError(e).message)); };
  useEffect(load, []);
  if (err) return <ErrorBanner message={err} onRetry={load} />;
  if (!data) return <Spinner label="Loading metric definitions" />;
  return (
    <div className="space-y-5">
      <div className="grid gap-4 lg:grid-cols-2">
        {data.metrics.map((m) => (
          <article key={m.id} className="card card-pad space-y-2">
            <div className="flex flex-wrap items-center gap-2"><h3 className="font-semibold">{m.name}</h3><Badge>{m.unit}</Badge>{m.source && <Badge tone="blue">{m.source}</Badge>}</div>
            <p className="text-sm text-slate-800">{m.definition}</p>
            {m.sql && <pre className="overflow-x-auto rounded bg-slate-900 p-2 font-mono text-xs text-slate-100"><code>{m.sql}</code></pre>}
            {m.synonyms && m.synonyms.length > 0 && <p className="text-xs text-slate-600"><span className="font-semibold">Synonyms:</span> {m.synonyms.join(", ")}</p>}
            {m.caveats && m.caveats.length > 0 && <ul className="list-disc pl-5 text-xs text-amber-900">{m.caveats.map((c, i) => <li key={i}>{c}</li>)}</ul>}
          </article>
        ))}
      </div>
      {data.global_rules && (
        <section className="card card-pad"><h3 className="mb-2 font-semibold">Global rules</h3>
          <dl className="space-y-2">{Object.entries(data.global_rules).map(([k, v]) => <div key={k}><dt className="text-sm font-medium">{humanize(k)}</dt><dd className="text-sm text-slate-700">{v}</dd></div>)}</dl></section>
      )}
    </div>
  );
}
