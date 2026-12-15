import type { AskResponse } from "../types/api";
import { Badge } from "./StatusBadge";
import { formatMs, humanize } from "../lib/format";

export default function ExecutionPanel({ r }: { r: AskResponse }) {
  const m = r.meta;
  const rows: [string, string][] = [
    ["Request ID", m.request_id],
    ["SQL execution time", formatMs(m.duration_ms)],
    ["Total pipeline time", formatMs(m.total_ms)],
    ["Rows returned", m.row_count.toLocaleString("en-IN")],
    ["Truncated", m.truncated ? "Yes" : "No"],
    ["Row limit", m.row_limit.toLocaleString("en-IN")],
    ["Timeout", `${m.timeout_s} s`],
    ["Execution mode", m.execution_mode === "live_llm" ? "Live LLM" : m.fallback_note ? "Rule-based demo planner (fallback; the live LLM was unavailable)" : "Rule-based demo planner (not an LLM)"],
    ["Provider", m.provider ?? "none"],
    ["Model", m.model ?? "none"],
    ["LLM calls", String(m.llm_calls)],
    ["SQL generation attempts", String(m.attempts)],
    ["Validation", humanize(m.validation)],
  ];
  if (m.fallback_note) rows.push(["Fallback note", m.fallback_note]);
  return (
    <div className="space-y-5">
      <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {rows.map(([k, v]) => (
          <div key={k} className="rounded-md border border-slate-200 px-3 py-1.5"><dt className="text-xs text-slate-600">{k}</dt><dd className="break-words text-[13px] font-medium text-slate-900">{v}</dd></div>
        ))}
      </dl>
      <section>
        <h4 className="label-xs mb-2">Pipeline trace</h4>
        {r.trace.length === 0 ? <p className="text-sm text-slate-600">No trace steps were recorded.</p> : (
          <ol className="space-y-1.5">
            {r.trace.map((s, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 text-sm">
                <Badge tone={s.status === "ok" ? "green" : s.status === "failed" ? "red" : "slate"}>{s.status}</Badge>
                <span className="font-medium">{humanize(s.stage)}</span>
                <span className="text-slate-700">{s.detail}</span>
                <span className="ml-auto text-xs tabular-nums text-slate-500">{formatMs(s.duration_ms)}</span>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
