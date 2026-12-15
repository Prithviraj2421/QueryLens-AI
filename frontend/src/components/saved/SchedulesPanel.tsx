import { useState } from "react";
import { CalendarClock, Play, Trash2 } from "lucide-react";
import type { Digest, Frequency, SavedQuestion, Schedule } from "../../types/api";
import { Badge } from "../StatusBadge";
import EmptyState from "../EmptyState";
import { formatTimestamp, humanize } from "../../lib/format";
import StatusBadge from "../StatusBadge";

interface Props {
  saved: SavedQuestion[]; schedules: Schedule[]; digests: Digest[]; busyId: number | null;
  onCreate: (savedId: number, f: Frequency) => void; onRun: (id: number) => void; onDelete: (id: number) => void;
}

export default function SchedulesPanel({ saved, schedules, digests, busyId, onCreate, onRun, onDelete }: Props) {
  const [sid, setSid] = useState<number | "">("");
  const [freq, setFreq] = useState<Frequency>("weekly");
  const title = (id: number) => saved.find((s) => s.id === id)?.title ?? `Saved #${id}`;
  return (
    <section className="space-y-4" aria-label="Scheduled digests">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-base font-semibold">Scheduled digests</h2>
        <Badge tone="amber">Simulated - no email is sent</Badge>
      </div>
      <form className="card card-pad flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (sid !== "") onCreate(sid, freq); }}>
        <label className="text-xs text-slate-700">Saved question
          <select className="input mt-1 w-64" value={sid} onChange={(e) => setSid(e.target.value ? Number(e.target.value) : "")}>
            <option value="">Select…</option>{saved.map((s) => <option key={s.id} value={s.id}>{s.title}</option>)}
          </select></label>
        <label className="text-xs text-slate-700">Frequency
          <select className="input mt-1 w-32" value={freq} onChange={(e) => setFreq(e.target.value as Frequency)}>
            <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label>
        <button className="btn btn-primary" type="submit" disabled={sid === ""}><CalendarClock size={14} aria-hidden="true" /> Create schedule</button>
      </form>
      {schedules.length === 0 ? <EmptyState title="No schedules yet">Create a schedule to generate a simulated digest from a saved question.</EmptyState> : (
        <ul className="card divide-y divide-slate-100">
          {schedules.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
              <span className="min-w-0 flex-1"><span className="font-medium">{title(s.saved_question_id)}</span> <span className="text-slate-600">· {humanize(s.frequency)} · last run {formatTimestamp(s.last_run_at)}</span></span>
              <button className="btn btn-sm" onClick={() => onRun(s.id)} disabled={busyId === s.id}><Play size={14} aria-hidden="true" /> {busyId === s.id ? "Running…" : "Run now"}</button>
              <button className="btn btn-danger btn-sm" onClick={() => onDelete(s.id)} aria-label={`Delete schedule for ${title(s.saved_question_id)}`}><Trash2 size={14} aria-hidden="true" /></button>
            </li>
          ))}
        </ul>
      )}
      <div>
        <h3 className="mb-2 text-sm font-semibold">Generated digests</h3>
        {digests.length === 0 ? <p className="text-sm text-slate-600">No digests generated yet.</p> : (
          <ul className="space-y-2">
            {digests.map((d) => (
              <li key={d.id} className="card card-pad text-sm">
                <div className="mb-1 flex flex-wrap items-center gap-2"><StatusBadge outcome={d.outcome} /><Badge tone="amber">Simulated</Badge><span className="text-xs text-slate-600">{title(d.saved_question_id)} · {formatTimestamp(d.generated_at)} · {d.row_count} rows</span></div>
                <p className="text-slate-900">{d.headline}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
