import { useState } from "react";
import { Bookmark, Check } from "lucide-react";
import { api } from "../services/api";
import { toApiError } from "../services/errors";

export default function SaveQuestion({ question }: { question: string }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [folder, setFolder] = useState("General");
  const [state, setState] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState<string | null>(null);

  const save = async () => {
    setState("saving"); setError(null);
    try {
      await api.save({ question, title: title.trim() || null, folder: folder.trim() || "General" });
      setState("saved"); setOpen(false);
    } catch (e) {
      setError(toApiError(e).message); setState("idle");
    }
  };

  if (state === "saved") return <span className="inline-flex items-center gap-1 text-sm font-medium text-emerald-800"><Check size={14} aria-hidden="true" /> Saved</span>;
  if (!open) return <button className="btn btn-sm" onClick={() => setOpen(true)}><Bookmark size={14} aria-hidden="true" /> Save question</button>;
  return (
    <form className="flex flex-wrap items-end gap-2 rounded-md border border-slate-200 bg-slate-50 p-2" onSubmit={(e) => { e.preventDefault(); void save(); }}>
      <label className="text-xs text-slate-700">Title (optional)<input className="input mt-1 w-48" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} /></label>
      <label className="text-xs text-slate-700">Folder<input className="input mt-1 w-36" value={folder} maxLength={60} onChange={(e) => setFolder(e.target.value)} /></label>
      <button type="submit" className="btn btn-primary btn-sm" disabled={state === "saving"}>{state === "saving" ? "Saving…" : "Save"}</button>
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>Cancel</button>
      {error && <span role="alert" className="w-full text-xs text-red-700">{error}</span>}
    </form>
  );
}
