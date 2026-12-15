import { User } from "lucide-react";
import type { Turn } from "../store/useAppStore";
import AnswerCard from "./AnswerCard";
import ProgressStages from "./ProgressStages";
import { TransportError } from "./OutcomeStates";

export default function TurnView({ turn, onAsk, onRetry }: { turn: Turn; onAsk: (q: string) => void; onRetry: (id: string) => void }) {
  return (
    <section className="space-y-3" aria-label={`Analysis: ${turn.question}`}>
      <div className="flex items-start gap-2.5">
        <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-800 text-white" aria-hidden="true"><User size={14} /></span>
        <h2 className="pt-0.5 text-base font-semibold text-slate-900">{turn.question}</h2>
      </div>
      <div className="md:pl-9">
        {turn.status === "loading" && <div className="card card-pad"><ProgressStages /></div>}
        {turn.status === "error" && turn.error && (
          <TransportError kind={turn.error.kind} message={turn.error.message} retryAfterS={turn.error.retryAfterS} onRetry={() => onRetry(turn.id)} />
        )}
        {turn.status === "done" && turn.response && <AnswerCard r={turn.response} onAsk={onAsk} onRetry={() => onRetry(turn.id)} />}
      </div>
    </section>
  );
}
