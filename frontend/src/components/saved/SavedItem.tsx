import { useState } from "react";
import { Download, FolderInput, Play, Trash2 } from "lucide-react";
import type { AskResponse, SavedQuestion } from "../../types/api";
import AnswerCard from "../AnswerCard";
import { Spinner } from "../PageHeader";
import { downloadCsv } from "../../lib/csv";
import { formatTimestamp } from "../../lib/format";

export type RunState = { loading: boolean; r?: AskResponse; error?: string };
interface Props {
  q: SavedQuestion; run?: RunState; folders: string[];
  onRun: () => void; onDelete: () => void; onMove: (folder: string) => void;
}

export default function SavedItem({ q, run, folders, onRun, onDelete, onMove }: Props) {
  const [moving, setMoving] = useState(false);
  const [folder, setFolder] = useState(q.folder);
  const [confirm, setConfirm] = useState(false);
  const table = run?.r?.table;
  return (
    <li className="card card-pad space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-semibold text-slate-900">{q.title}</h3>
          {q.title !== q.question && <p className="text-sm text-slate-700">{q.question}</p>}
          <p className="mt-0.5 text-xs text-slate-500">Saved {formatTimestamp(q.created_at)} · last run {formatTimestamp(q.last_run_at)}</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          <button className="btn btn-primary btn-sm" onClick={onRun} disabled={run?.loading}><Play size={14} aria-hidden="true" /> Re-run</button>
          {table && table.rows.length > 0 && <button className="btn btn-sm" onClick={() => downloadCsv(table, q.title)}><Download size={14} aria-hidden="true" /> CSV</button>}
          <button className="btn btn-sm" onClick={() => setMoving(!moving)} aria-expanded={moving}><FolderInput size={14} aria-hidden="true" /> Move</button>
          {confirm ? (
            <><button className="btn btn-danger btn-sm" onClick={onDelete}>Confirm delete</button><button className="btn btn-sm" onClick={() => setConfirm(false)}>Cancel</button></>
          ) : <button className="btn btn-danger btn-sm" onClick={() => setConfirm(true)} aria-label={`Delete ${q.title}`}><Trash2 size={14} aria-hidden="true" /> Delete</button>}
        </div>
      </div>
      {moving && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (folder.trim()) { onMove(folder.trim()); setMoving(false); } }}>
          <label className="text-xs text-slate-700">Folder
            <input list={`folders-${q.id}`} className="input mt-1 w-48" value={folder} maxLength={60} onChange={(e) => setFolder(e.target.value)} />
          </label>
          <datalist id={`folders-${q.id}`}>{folders.map((f) => <option key={f} value={f} />)}</datalist>
          <button className="btn btn-primary btn-sm" type="submit">Move</button>
        </form>
      )}
      {run?.loading && <Spinner label="Re-running in a fresh context" />}
      {run?.error && <p role="alert" className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-900">{run.error}</p>}
      {run?.r && <AnswerCard r={run.r} hideSave />}
    </li>
  );
}
