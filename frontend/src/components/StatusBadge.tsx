import type { ReactNode } from "react";
import type { Outcome } from "../types/api";
import { humanize } from "../lib/format";

export type Tone = "green" | "red" | "amber" | "slate" | "blue";
const TONES: Record<Tone, string> = {
  green: "border-emerald-300 bg-emerald-50 text-emerald-900",
  red: "border-red-300 bg-red-50 text-red-900",
  amber: "border-amber-300 bg-amber-50 text-amber-900",
  slate: "border-slate-300 bg-slate-100 text-slate-800",
  blue: "border-sky-300 bg-sky-50 text-sky-900",
};

export function Badge({ tone = "slate", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return <span className={`badge ${TONES[tone]}`} title={title}>{children}</span>;
}

/** Outcome -> simplified audit class: success | refused | error (plus neutral outcomes). */
export function outcomeTone(o: Outcome): Tone {
  switch (o) {
    case "success": return "green";
    case "refused": return "red";
    case "timeout": case "provider_failure": case "generation_failure": case "internal_error": return "red";
    case "empty_result": case "clarification_required": case "unsupported": return "amber";
    default: return "slate";
  }
}

export function outcomeClass(o: Outcome): "success" | "refused" | "error" | "other" {
  if (o === "success") return "success";
  if (o === "refused") return "refused";
  if (["timeout", "provider_failure", "generation_failure", "internal_error"].includes(o)) return "error";
  return "other";
}

export default function StatusBadge({ outcome }: { outcome: Outcome }) {
  return <Badge tone={outcomeTone(outcome)}>{humanize(outcome)}</Badge>;
}
