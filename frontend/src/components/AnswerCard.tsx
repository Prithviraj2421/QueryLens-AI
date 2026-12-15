import { AlertTriangle, Cpu, Sparkles } from "lucide-react";
import type { AskResponse } from "../types/api";
import ChartRenderer from "./ChartRenderer";
import ResultTable from "./ResultTable";
import SqlViewer from "./SqlViewer";
import EvidencePanel from "./EvidencePanel";
import ExecutionPanel from "./ExecutionPanel";
import Tabs, { type TabDef } from "./Tabs";
import OutcomeState from "./OutcomeStates";
import SaveQuestion from "./SaveQuestion";
import { Badge } from "./StatusBadge";
import { formatMs } from "../lib/format";

interface Props {
  r: AskResponse;
  onAsk?: (q: string) => void;
  onRetry?: () => void;
  /** Hide the save button (e.g. when the card is already a saved question). */
  hideSave?: boolean;
}

const noop = () => {};

export function modeText(m: AskResponse["meta"]): string {
  return m.execution_mode === "live_llm" ? `Live LLM${m.provider || m.model ? `: ${m.provider ?? "?"}/${m.model ?? "?"}` : ""}` : "Rule-based demo planner - not an LLM";
}

export default function AnswerCard({ r, onAsk = noop, onRetry, hideSave }: Props) {
  const analysed = r.outcome === "success" || r.outcome === "empty_result";
  const e = r.explanation;
  const live = r.meta.execution_mode === "live_llm";
  const tabs: TabDef[] = [];
  if (r.table && r.outcome === "success") tabs.push({ id: "table", label: "Table", content: <ResultTable table={r.table} exportName={r.question} /> });
  if (r.sql) tabs.push({ id: "sql", label: "SQL", content: <SqlViewer sql={r.sql} /> });
  if (e || analysed) tabs.push({ id: "evidence", label: "Evidence", content: <EvidencePanel r={r} /> });
  tabs.push({ id: "exec", label: "Execution", content: <ExecutionPanel r={r} /> });
  // A single-value KPI chart would repeat the key-figure tile above it.
  const showChart = r.chart && !(r.chart.type === "kpi" && (e?.facts.length ?? 0) > 0);

  return (
    <article className="card overflow-hidden" aria-label={`Answer to: ${r.question}`}>
      <header className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-slate-200 bg-slate-50 px-4 py-2">
        <Badge tone={live ? "blue" : "amber"}>{live ? <Sparkles size={12} aria-hidden="true" /> : <Cpu size={12} aria-hidden="true" />}{modeText(r.meta)}</Badge>
        <Badge tone={r.meta.validation === "passed" ? "green" : r.meta.validation === "blocked" ? "red" : "slate"}>Read-only policy: {r.meta.validation.replace("_", " ")}</Badge>
        {analysed && <span className="text-xs text-slate-600">{r.meta.row_count.toLocaleString("en-IN")} rows · {formatMs(r.meta.total_ms)}</span>}
      </header>
      <div className="space-y-4 p-4">
        {r.meta.fallback_note && (
          <div role="status" data-testid="fallback-notice" className="flex gap-2.5 rounded-md border border-amber-300 bg-amber-50 px-3 py-2.5 text-sm text-amber-950">
            <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-700" aria-hidden="true" />
            <div><div className="font-semibold">Answered by the rule-based planner because the live LLM was unavailable</div><div className="mt-0.5 text-[13px] text-amber-900">{r.meta.fallback_note}</div></div>
          </div>
        )}
        {analysed && r.resolved_question && (
          <p className="text-sm text-slate-700" data-testid="interpreted-as">
            <span className="label-xs mr-2">Interpreted as</span><span className="font-medium text-slate-900">{r.resolved_question}</span>
          </p>
        )}
        {r.outcome === "success" && e ? (
          <>
            <p className="text-lg font-semibold leading-snug text-slate-900">{e.answer}</p>
            {e.facts.length > 0 && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4" aria-label="Key figures">
                {e.facts.map((f, i) => (
                  <div key={i} className="min-w-0 rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
                    <div className="label-xs truncate" title={f.label}>{f.label}</div>
                    <div className="mt-0.5 truncate text-lg font-semibold tabular-nums text-slate-900" title={f.formatted}>{f.formatted}</div>
                  </div>
                ))}
              </div>
            )}
            {showChart && r.chart && <ChartRenderer spec={r.chart} />}
          </>
        ) : (
          <OutcomeState r={r} onAsk={onAsk} onRetry={onRetry} />
        )}
        {(analysed || r.sql || r.trace.length > 0) && r.outcome !== "clarification_required" && r.outcome !== "refused" && <Tabs tabs={tabs} />}
        {r.outcome === "refused" && r.trace.length > 0 && <Tabs tabs={[{ id: "exec", label: "Execution", content: <ExecutionPanel r={r} /> }]} />}
        {r.outcome === "success" && (r.suggestions.length > 0 || !hideSave) && (
          <footer className="flex flex-wrap items-start justify-between gap-3 border-t border-slate-200 pt-3">
            {/* Follow-ups only make sense where there is a conversation to continue (Ask Data). */}
            <div className="flex flex-wrap items-center gap-1.5" aria-label="Follow-up suggestions">
              {onAsk !== noop && r.suggestions.map((s) => <button key={s} className="btn btn-sm" onClick={() => onAsk(s)}>{s}</button>)}
            </div>
            {!hideSave && <SaveQuestion question={r.question} />}
          </footer>
        )}
      </div>
    </article>
  );
}
