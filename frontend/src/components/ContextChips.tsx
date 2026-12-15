import { X } from "lucide-react";
import type { ContextChip } from "../types/api";

const KIND_STYLE: Record<ContextChip["kind"], string> = {
  metric: "border-emerald-300 bg-emerald-50 text-emerald-900",
  dimension: "border-sky-300 bg-sky-50 text-sky-900",
  period: "border-violet-300 bg-violet-50 text-violet-900",
  filter: "border-amber-300 bg-amber-50 text-amber-900",
  comparison: "border-rose-300 bg-rose-50 text-rose-900",
  entity: "border-slate-300 bg-slate-100 text-slate-800",
};

export default function ContextChips({ chips, onClear }: { chips: ContextChip[]; onClear?: () => void }) {
  if (chips.length === 0) return null;
  return (
    <div className="flex flex-wrap items-center gap-2" role="list" aria-label="Active conversation context">
      <span className="label-xs">Context</span>
      {chips.map((c, i) => (
        <span key={`${c.kind}-${c.value}-${i}`} role="listitem" className={`badge ${KIND_STYLE[c.kind]}`} title={c.kind}>
          <span className="opacity-70">{c.label}:</span> {c.value}
        </span>
      ))}
      {onClear && (
        <button className="btn btn-ghost btn-sm" onClick={onClear} aria-label="Clear all context">
          <X size={12} aria-hidden="true" /> Clear all
        </button>
      )}
    </div>
  );
}
