import { useEffect, useRef } from "react";
import { MessageSquarePlus, Sparkles } from "lucide-react";
import { useAppStore } from "../store/useAppStore";
import ModeBadge from "../components/ModeBadge";
import ContextChips from "../components/ContextChips";
import Composer from "../components/Composer";
import TurnView from "../components/TurnView";
import EmptyState from "../components/EmptyState";

export default function AskPage() {
  const { health, healthError, suggestions, turns, chips, busy, loadMeta, ask, retry, newConversation, clearContext } = useAppStore();
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { void loadMeta(); }, [loadMeta]);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, turns[turns.length - 1]?.status]);

  return (
    <div className="mx-auto flex min-h-full max-w-5xl flex-col px-4 py-5 md:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3 pb-4">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Ask Data</h1>
          <div className="mt-2"><ModeBadge health={health} error={healthError} /></div>
        </div>
        <button className="btn" onClick={() => void newConversation()} disabled={busy}><MessageSquarePlus size={16} aria-hidden="true" /> New conversation</button>
      </div>

      <div className="flex-1 space-y-6">
        {turns.length === 0 ? (
          <EmptyState icon={<Sparkles size={30} />} title="Ask a question about the retail data">
            <p>QueryLens translates your question into read-only SQL, runs it against the database, and shows the result next to the evidence: SQL, definitions, and verification checks.</p>
            {suggestions.length > 0 && (
              <div className="mt-4 flex flex-wrap justify-center gap-2" aria-label="Starter questions">
                {suggestions.map((s) => <button key={s} className="btn" onClick={() => void ask(s)} disabled={busy}>{s}</button>)}
              </div>
            )}
          </EmptyState>
        ) : (
          turns.map((t) => <TurnView key={t.id} turn={t} onAsk={(q) => void ask(q)} onRetry={(id) => void retry(id)} />)
        )}
        <div ref={endRef} />
      </div>

      <div className="sticky bottom-0 -mx-4 mt-6 space-y-2 border-t border-slate-200 bg-slate-50/95 px-4 pb-3 pt-3 backdrop-blur md:-mx-6 md:px-6">
        <ContextChips chips={chips} onClear={() => void clearContext()} />
        <Composer onSend={(q) => void ask(q)} disabled={busy} />
      </div>
    </div>
  );
}
