import { useCallback, useEffect, useState } from "react";
import { RefreshCw, ScrollText, Search } from "lucide-react";
import type { AuditRecord } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import StatusBadge from "../components/StatusBadge";
import AuditDrawer from "../components/AuditDrawer";
import { formatMs, formatTimestamp } from "../lib/format";

// Values accepted by GET /api/audit?status= (see backend audit/store.py STATUS_OUTCOMES).
const CHIPS = [
  { id: "", label: "All" }, { id: "success", label: "Success" }, { id: "refused", label: "Refused" },
  { id: "error", label: "Error" }, { id: "clarification", label: "Clarification" }, { id: "other", label: "Other" },
];

export default function AuditPage() {
  const [status, setStatus] = useState("");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<AuditRecord[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<AuditRecord | null>(null);

  const load = useCallback(() => {
    setErr(null);
    api.audit({ status: status || undefined, q: query || undefined }).then(setRows).catch((e) => setErr(toApiError(e).message));
  }, [status, query]);
  useEffect(load, [load]);

  // Debounce the search box so each keystroke does not hit the API.
  useEffect(() => { const t = setTimeout(() => setQuery(q.trim()), 300); return () => clearTimeout(t); }, [q]);

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 md:px-6">
      <PageHeader title="Query Audit" subtitle="Every request in this session is recorded: question, SQL, validation outcome and execution status." actions={<button className="btn" onClick={load}><RefreshCw size={14} aria-hidden="true" /> Refresh</button>} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
          {CHIPS.map((c) => (
            <button key={c.id} onClick={() => setStatus(c.id)} aria-pressed={status === c.id}
              className={`badge px-3 py-1 ${status === c.id ? "border-accent-700 bg-accent-700 text-white" : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"}`}>{c.label}</button>
          ))}
        </div>
        <div className="relative min-w-[220px] flex-1 sm:max-w-sm">
          <Search size={16} className="pointer-events-none absolute left-3 top-2.5 text-slate-500" aria-hidden="true" />
          <label htmlFor="audit-search" className="sr-only">Search questions and SQL</label>
          <input id="audit-search" className="input pl-9" placeholder="Search questions and SQL" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      {err && <ErrorBanner message={err} onRetry={load} />}
      {!rows && !err && <Spinner label="Loading audit log" />}
      {rows && rows.length === 0 && (
        <EmptyState icon={<ScrollText size={28} />} title={status || query ? "No records match these filters" : "No requests recorded yet"}>
          {status || query ? "Try clearing the filters." : "Ask a question in Ask Data and it will appear here."}
        </EmptyState>
      )}
      {rows && rows.length > 0 && (
        <div className="card overflow-auto">
          <table className="w-full min-w-[820px] border-collapse">
            <thead><tr>{["Time", "Question", "Outcome", "Execution", "Duration", "Rows", "Mode"].map((h) => <th key={h} className="th">{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.request_id} className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(r)}>
                  <td className="td whitespace-nowrap text-xs text-slate-600">{formatTimestamp(r.timestamp)}</td>
                  <td className="td max-w-md"><button className="text-left font-medium text-slate-900 underline-offset-2 hover:underline" onClick={(e) => { e.stopPropagation(); setOpen(r); }}>{r.question}</button></td>
                  <td className="td"><StatusBadge outcome={r.outcome} /></td>
                  <td className="td text-xs">{r.execution_status ?? "—"}</td>
                  <td className="td tabular-nums">{formatMs(r.duration_ms)}</td>
                  <td className="td tabular-nums">{r.row_count ?? "—"}</td>
                  <td className="td text-xs">{r.execution_mode === "live_llm" ? "Live LLM" : "Demo rules"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && <AuditDrawer rec={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
