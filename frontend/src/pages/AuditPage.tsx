import { useCallback, useEffect, useMemo, useState } from "react";
import { RefreshCw, ScrollText, Search } from "lucide-react";
import type { AuditRecord } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import StatusBadge from "../components/StatusBadge";
import AuditDrawer from "../components/AuditDrawer";
import { formatMs, formatTimestamp } from "../lib/format";
import { countByStatus, matchesQuery, matchesStatus, modeOf, type AuditStatus } from "../lib/audit";

const LIMIT = 500;
const CHIPS: { id: AuditStatus; label: string }[] = [
  { id: "", label: "All" }, { id: "success", label: "Success" }, { id: "refused", label: "Refused" },
  { id: "error", label: "Error" }, { id: "clarification", label: "Clarification" }, { id: "other", label: "Other" },
];

export default function AuditPage() {
  const [status, setStatus] = useState<AuditStatus>("");
  const [q, setQ] = useState("");
  const [all, setAll] = useState<AuditRecord[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [open, setOpen] = useState<AuditRecord | null>(null);

  const load = useCallback(() => {
    setErr(null);
    api.audit({ limit: LIMIT }).then(setAll).catch((e) => setErr(toApiError(e).message));
  }, []);
  useEffect(load, [load]);

  const counts = useMemo(() => countByStatus(all ?? []), [all]);
  const rows = useMemo(() => (all ?? []).filter((r) => matchesStatus(r, status) && matchesQuery(r, q)), [all, status, q]);
  const filtered = status !== "" || q.trim() !== "";

  return (
    <div className="mx-auto max-w-6xl px-4 py-5 md:px-6">
      <PageHeader title="Query Audit" subtitle="Every request in this session is recorded: question, SQL, validation outcome and execution status."
        actions={<button className="btn btn-sm" onClick={load}><RefreshCw size={14} aria-hidden="true" /> Refresh</button>} />
      <div className="mb-3 flex flex-wrap items-center gap-3">
        <div role="group" aria-label="Filter by status" className="flex flex-wrap gap-1.5">
          {CHIPS.map((c) => {
            const on = status === c.id;
            return (
              <button key={c.id} onClick={() => setStatus(c.id)} aria-pressed={on}
                className={`chip-toggle ${on ? "border-accent-700 bg-accent-700 text-white" : "border-slate-300 bg-white text-slate-800 hover:bg-slate-50"}`}>
                {c.label}<span className={`tabular-nums ${on ? "text-white/80" : "text-slate-500"}`}>{all ? counts[c.id] : "–"}</span>
              </button>
            );
          })}
        </div>
        <div className="relative min-w-[200px] flex-1 sm:max-w-xs">
          <Search size={15} className="pointer-events-none absolute left-2.5 top-2.5 text-slate-500" aria-hidden="true" />
          <label htmlFor="audit-search" className="sr-only">Search questions and SQL</label>
          <input id="audit-search" className="input py-1.5 pl-8" placeholder="Search questions and SQL" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      {err && <ErrorBanner message={err} onRetry={load} />}
      {!all && !err && <Spinner label="Loading audit log" />}
      {all && rows.length === 0 && (
        <EmptyState icon={<ScrollText size={28} />} title={filtered ? "No records match these filters" : "No requests recorded yet"}>
          {filtered ? "Try clearing the filters." : "Ask a question in Ask Data and it will appear here."}
        </EmptyState>
      )}
      {rows.length > 0 && (
        <div className="card overflow-auto">
          <table className="w-full min-w-[760px] border-collapse">
            <thead><tr>{["Time", "Status", "Question", "Duration", "Rows", "Mode"].map((h, i) => <th key={h} className={`th ${i === 3 || i === 4 ? "text-right" : ""}`}>{h}</th>)}</tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.request_id} className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(r)}>
                  <td className="td-dense whitespace-nowrap text-xs text-slate-600">{formatTimestamp(r.timestamp)}</td>
                  <td className="td-dense"><StatusBadge outcome={r.outcome} /></td>
                  <td className="td-dense max-w-md"><button className="block max-w-full truncate py-1 text-left font-medium text-slate-900 hover:underline" title={r.question} onClick={(e) => { e.stopPropagation(); setOpen(r); }}>{r.question}</button></td>
                  <td className="td-dense text-right tabular-nums">{formatMs(r.duration_ms)}</td>
                  <td className="td-dense text-right tabular-nums">{r.row_count ?? "—"}</td>
                  <td className="td-dense whitespace-nowrap text-xs">{modeOf(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-slate-100 px-3 py-1.5 text-xs text-slate-500">
            {rows.length} of {all?.length ?? 0} records{all && all.length >= LIMIT ? ` (latest ${LIMIT} loaded)` : ""}. Click a row for SQL and validation detail.
          </p>
        </div>
      )}
      {open && <AuditDrawer rec={open} onClose={() => setOpen(null)} />}
    </div>
  );
}
