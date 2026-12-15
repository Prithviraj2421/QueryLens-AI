import { useCallback, useEffect, useMemo, useState } from "react";
import { Bookmark, Plus } from "lucide-react";
import type { Digest, Frequency, SavedQuestion, Schedule } from "../types/api";
import { api } from "../services/api";
import { toApiError } from "../services/errors";
import PageHeader, { ErrorBanner, Spinner } from "../components/PageHeader";
import EmptyState from "../components/EmptyState";
import SavedItem, { type RunState } from "../components/saved/SavedItem";
import SchedulesPanel from "../components/saved/SchedulesPanel";

export default function SavedPage() {
  const [saved, setSaved] = useState<SavedQuestion[] | null>(null);
  const [schedules, setSchedules] = useState<Schedule[]>([]);
  const [digests, setDigests] = useState<Digest[]>([]);
  const [runs, setRuns] = useState<Record<number, RunState>>({});
  const [err, setErr] = useState<string | null>(null);
  const [busySchedule, setBusySchedule] = useState<number | null>(null);
  const [nq, setNq] = useState(""); const [nf, setNf] = useState("General");

  const load = useCallback(async () => {
    setErr(null);
    try {
      const [s, sc, d] = await Promise.all([api.saved(), api.schedules(), api.digests()]);
      setSaved(s); setSchedules(sc); setDigests(d);
    } catch (e) { setErr(toApiError(e).message); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  // Wrap mutations so every failure is surfaced to the user rather than swallowed.
  const guard = async (fn: () => Promise<unknown>) => { try { await fn(); setErr(null); } catch (e) { setErr(toApiError(e).message); } };

  const grouped = useMemo(() => {
    const g = new Map<string, SavedQuestion[]>();
    (saved ?? []).forEach((s) => g.set(s.folder, [...(g.get(s.folder) ?? []), s]));
    return [...g.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [saved]);
  const folders = grouped.map(([f]) => f);

  const run = async (id: number) => {
    setRuns((r) => ({ ...r, [id]: { loading: true } }));
    try { const r = await api.runSaved(id); setRuns((x) => ({ ...x, [id]: { loading: false, r } })); void load(); }
    catch (e) { setRuns((x) => ({ ...x, [id]: { loading: false, error: toApiError(e).message } })); }
  };

  return (
    <div className="mx-auto max-w-5xl space-y-8 px-4 py-5 md:px-6">
      <div>
        <PageHeader title="Saved Questions" subtitle="Re-run a saved question in a fresh context, export the rows, or schedule a simulated digest." />
        {err && <div className="mb-3"><ErrorBanner message={err} onRetry={() => void load()} /></div>}
        <form className="card card-pad mb-5 flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); if (nq.trim()) void guard(async () => { await api.save({ question: nq.trim(), folder: nf.trim() || "General" }); setNq(""); await load(); }); }}>
          <label className="min-w-[240px] flex-1 text-xs text-slate-700">New saved question
            <input className="input mt-1" value={nq} maxLength={500} onChange={(e) => setNq(e.target.value)} placeholder="e.g. Show monthly net sales trend for 2025" /></label>
          <label className="text-xs text-slate-700">Folder<input className="input mt-1 w-40" value={nf} maxLength={60} onChange={(e) => setNf(e.target.value)} /></label>
          <button className="btn btn-primary" type="submit" disabled={!nq.trim()}><Plus size={14} aria-hidden="true" /> Save</button>
        </form>
        {!saved && !err && <Spinner label="Loading saved questions" />}
        {saved && saved.length === 0 && <EmptyState icon={<Bookmark size={28} />} title="Nothing saved yet">Save a question from an answer card in Ask Data, or add one above.</EmptyState>}
        {grouped.map(([folder, items]) => (
          <section key={folder} className="mb-6" aria-label={`Folder ${folder}`}>
            <h2 className="label-xs mb-2">{folder} ({items.length})</h2>
            <ul className="space-y-3">
              {items.map((q) => (
                <SavedItem key={q.id} q={q} run={runs[q.id]} folders={folders} onRun={() => void run(q.id)}
                  onDelete={() => void guard(async () => { await api.deleteSaved(q.id); await load(); })}
                  onMove={(f) => void guard(async () => { await api.patchSaved(q.id, { folder: f }); await load(); })} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      {saved && <SchedulesPanel saved={saved} schedules={schedules} digests={digests} busyId={busySchedule}
        onCreate={(id, f: Frequency) => void guard(async () => { await api.createSchedule({ saved_question_id: id, frequency: f }); await load(); })}
        onDelete={(id) => void guard(async () => { await api.deleteSchedule(id); await load(); })}
        onRun={(id) => void guard(async () => { setBusySchedule(id); try { await api.runSchedule(id); await load(); } finally { setBusySchedule(null); } })} />}
    </div>
  );
}
