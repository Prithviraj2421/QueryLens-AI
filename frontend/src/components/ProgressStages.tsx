import { useEffect, useState } from "react";
import { Check } from "lucide-react";

export const STAGES = ["Understanding question", "Generating SQL", "Validating", "Executing", "Explaining"];

/**
 * Time-based staged indicator. It is purely indicative (the backend streams no progress): it
 * advances while waiting but parks on the last stage, and the parent unmounts it as soon as the
 * real response arrives, so it can never claim completion by itself.
 */
export default function ProgressStages({ stepMs = 900 }: { stepMs?: number }) {
  const [step, setStep] = useState(0);
  useEffect(() => {
    const t = setInterval(() => setStep((s) => Math.min(s + 1, STAGES.length - 1)), stepMs);
    return () => clearInterval(t);
  }, [stepMs]);
  return (
    <ol className="flex flex-wrap gap-x-4 gap-y-2" aria-label="Analysis progress" role="status">
      {STAGES.map((s, i) => (
        <li key={s} className={`flex items-center gap-1.5 text-sm ${i < step ? "text-emerald-800" : i === step ? "font-semibold text-slate-900" : "text-slate-500"}`}
          aria-current={i === step ? "step" : undefined}>
          {i < step ? <Check size={14} aria-hidden="true" /> : i === step ? <span className="h-3 w-3 animate-pulse rounded-full bg-accent-600" aria-hidden="true" /> : <span className="h-3 w-3 rounded-full border border-slate-300" aria-hidden="true" />}
          {s}
        </li>
      ))}
    </ol>
  );
}
