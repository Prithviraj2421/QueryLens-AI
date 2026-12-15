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

export default function AnswerCard({ r, onAsk = noop, onRetry, hideSave }: Props) {
  const analysed = r.outcome === "success" || r.outcome === "empty_result";
  const e = r.explanation;
  const tabs: TabDef[] = [];
  if (r.table && r.outcome === "success") tabs.push({ id: "table", label: "Table", content: <ResultTable table={r.table} exportName={r.question} /> });
  if (r.sql) tabs.push({ id: "sql", label: "SQL", content: <SqlViewer sql={r.sql} /> });
  if (e) tabs.push({ id: "evidence", label: "Explanation & Evidence", content: <EvidencePanel r={r} /> });
  tabs.push({ id: "exec", label: "Execution", content: <ExecutionPanel r={r} /> });

  return (
    <article className="card overflow-hidden" aria-label={`Answer to: ${r.question}`}>
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2">
        <Badge tone={r.meta.execution_mode === "live_llm" ? "blue" : "amber"}>{r.meta.execution_mode === "live_llm" ? `Live LLM${r.meta.model ? `: ${r.meta.model}` : ""}` : "Demo rules"}</Badge>
        <Badge tone={r.meta.validation === "passed" ? "green" : r.meta.validation === "blocked" ? "red" : "slate"}>SQL validation: {r.meta.validation.replace("_", " ")}</Badge>
        {analysed && <span className="text-xs text-slate-600">{r.meta.row_count} rows · {formatMs(r.meta.total_ms)}</span>}
      </header>
      <div className="space-y-5 p-4 md:p-5">
        {r.outcome === "success" && e ? (
          <>
            <p className="text-lg font-semibold leading-snug text-slate-900">{e.answer}</p>
            {e.facts.length > 0 && (
              <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4" aria-label="Key figures">
                {e.facts.map((f, i) => (
                  <div key={i} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5">
                    <div className="label-xs">{f.label}</div>
                    <div className="mt-0.5 text-xl font-semibold tabular-nums text-slate-900">{f.formatted}</div>
                  </div>
                ))}
              </div>
            )}
            {r.chart && <ChartRenderer spec={r.chart} />}
          </>
        ) : (
          <OutcomeState r={r} onAsk={onAsk} onRetry={onRetry} />
        )}
        {(analysed || r.sql || r.trace.length > 0) && r.outcome !== "clarification_required" && r.outcome !== "refused" && <Tabs tabs={tabs} />}
        {r.outcome === "refused" && r.trace.length > 0 && <Tabs tabs={[{ id: "exec", label: "Execution", content: <ExecutionPanel r={r} /> }]} />}
        {r.outcome === "success" && (
          <footer className="flex flex-wrap items-start justify-between gap-3 border-t border-slate-200 pt-4">
            <div className="flex flex-wrap items-center gap-2" aria-label="Follow-up suggestions">
              {r.suggestions.map((s) => <button key={s} className="btn btn-sm" onClick={() => onAsk(s)} disabled={onAsk === noop}>{s}</button>)}
            </div>
            {!hideSave && <SaveQuestion question={r.question} />}
          </footer>
        )}
      </div>
    </article>
  );
}
