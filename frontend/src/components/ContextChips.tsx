import { X } from "lucide-react";
import type { ContextChip } from "../types/api";

const KIND_STYLE: Record<ContextChip["kind"], string> = {
  metric: "border-teal-300 bg-teal-50 text-teal-900",
  dimension: "border-sky-300 bg-sky-50 text-sky-900",
  period: "border-violet-300 bg-violet-50 text-violet-900",
  filter: "border-amber-300 bg-amber-50 text-amber-900",
  comparison: "border-rose-300 bg-rose-50 text-rose-900",
  // Entities are remembered so follow-ups like "show that by month" can refer to them; they are NOT applied as filters.
  entity: "border-dashed border-slate-300 bg-white text-slate-700",
};

export function chipLabel(c: ContextChip): string {
  return c.kind === "entity" ? "Top result" : c.label;
}

export default function ContextChips({ chips, onClear, error }: { chips: ContextChip[]; onClear?: () => void; error?: string | null }) {
  if (chips.length === 0 && !error) return null;
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="list" aria-label="Active conversation context">
      <span className="label-xs mr-1">Context</span>
      {chips.map((c, i) => (
        <span key={`${c.kind}-${c.value}-${i}`} role="listitem" className={`badge ${KIND_STYLE[c.kind]}`}
          title={c.kind === "entity" ? "Remembered from the last answer so follow-ups can refer to it. Not applied as a filter." : `Carried into your next question (${c.kind})`}>
          <span className="opacity-70">{chipLabel(c)}:</span> {c.value}
        </span>
      ))}
      {onClear && chips.length > 0 && (
        <button className="btn btn-ghost btn-sm" onClick={onClear} aria-label="Clear all context">
          <X size={12} aria-hidden="true" /> Clear context
        </button>
      )}
      {error && <span role="alert" className="text-xs font-medium text-red-700">Could not clear context: {error}</span>}
    </div>
  );
}
