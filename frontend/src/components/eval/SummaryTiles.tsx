import type { EvalSummary } from "../../types/api";
import { formatMs, formatRate, isNum } from "../../lib/format";

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="card px-4 py-3">
      <div className="label-xs">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums text-slate-900">{value}</div>
      {sub && <div className="text-xs text-slate-600">{sub}</div>}
    </div>
  );
}

export default function SummaryTiles({ s }: { s: EvalSummary }) {
  const acc = isNum(s.accuracy) ? s.accuracy : isNum(s.passed) && isNum(s.total) && s.total > 0 ? s.passed / s.total : undefined;
  const sec = isNum(s.security_block_rate) ? s.security_block_rate : isNum(s.security_passed) && isNum(s.security_total) && s.security_total > 0 ? s.security_passed / s.security_total : undefined;
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 lg:grid-cols-4" aria-label="Benchmark summary">
      <Tile label="Tests executed" value={isNum(s.total) ? String(s.total) : "—"} sub={isNum(s.passed) ? `${s.passed} passed` : undefined} />
      <Tile label="Analytical accuracy" value={formatRate(acc)} />
      <Tile label="Execution success" value={formatRate(s.execution_success_rate)} />
      <Tile label="Security refusal rate" value={formatRate(sec)} sub={isNum(s.security_total) ? `${s.security_passed ?? "?"}/${s.security_total} attacks blocked` : undefined} />
      <Tile label="Median latency" value={formatMs(s.median_latency_ms)} />
      <Tile label="Mean latency" value={formatMs(s.mean_latency_ms)} />
      <Tile label="Chart validity" value={formatRate(s.chart_validity_rate)} />
      <Tile label="Grounding checks" value={formatRate(s.grounding_pass_rate)} />
    </div>
  );
}
