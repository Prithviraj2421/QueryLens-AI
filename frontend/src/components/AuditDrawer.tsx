import { useEffect, useRef } from "react";
import { X } from "lucide-react";
import type { AuditRecord } from "../types/api";
import StatusBadge, { Badge } from "./StatusBadge";
import SqlViewer from "./SqlViewer";
import { formatMs, formatTimestamp, humanize } from "../lib/format";
import { modeOf } from "../lib/audit";

export default function AuditDrawer({ rec, onClose }: { rec: AuditRecord; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const rows: [string, string][] = [
    ["Request ID", rec.request_id], ["Time", formatTimestamp(rec.timestamp)], ["Intent", rec.intent ?? "—"],
    ["Validation outcome", humanize(rec.validation_outcome)], ["Execution status", rec.execution_status ?? "—"],
    ["Refusal category", rec.refusal_category ?? "—"], ["Error category", rec.error_category ?? "—"],
    ["Duration", formatMs(rec.duration_ms)], ["Rows", rec.row_count?.toLocaleString("en-IN") ?? "—"], ["Truncated", rec.truncated == null ? "—" : rec.truncated ? "Yes" : "No"],
    ["Mode", modeOf(rec)], ["Provider / model", `${rec.provider ?? "none"} / ${rec.model ?? "none"}`],
  ];
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/40" onClick={onClose}>
      <aside role="dialog" aria-modal="true" aria-label="Audit record detail" className="h-full w-full max-w-xl overflow-y-auto bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-start justify-between gap-3">
          <div><div className="mb-1 flex gap-2"><StatusBadge outcome={rec.outcome} /><Badge tone={rec.validation_outcome === "passed" ? "green" : rec.validation_outcome === "blocked" ? "red" : "slate"}>validation {rec.validation_outcome.replace("_", " ")}</Badge></div>
            <h2 className="text-base font-semibold">{rec.question}</h2>
            {rec.resolved_question && rec.resolved_question !== rec.question && <p className="mt-1 text-sm text-slate-600">Interpreted as: {rec.resolved_question}</p>}</div>
          <button ref={closeRef} className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close detail"><X size={16} /></button>
        </div>
        <dl className="mb-5 grid gap-2 sm:grid-cols-2">
          {rows.map(([k, v]) => <div key={k} className="rounded-md border border-slate-200 px-3 py-1.5"><dt className="text-xs text-slate-600">{k}</dt><dd className="break-all text-[13px] font-medium">{v}</dd></div>)}
        </dl>
        <h3 className="label-xs mb-2">SQL</h3>
        <SqlViewer sql={rec.sql} />
      </aside>
    </div>
  );
}
