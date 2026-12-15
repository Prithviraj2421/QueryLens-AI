import { useEffect, useRef } from "react";
import { Database, MessageSquarePlus, ShieldCheck, TextSearch } from "lucide-react";
import { useAppStore } from "../store/useAppStore";
import ModeBadge from "../components/ModeBadge";
import ContextChips from "../components/ContextChips";
import Composer from "../components/Composer";
import TurnView from "../components/TurnView";

const HOW = [
  { icon: TextSearch, title: "Plan", text: "Your question is mapped to metric definitions and a SQL query." },
  { icon: ShieldCheck, title: "Validate", text: "Only read-only SELECTs over approved tables and views are run." },
  { icon: Database, title: "Show your work", text: "The result, SQL, interpretation and checks are shown together." },
];

export default function AskPage() {
  const { health, healthError, suggestions, turns, chips, contextError, busy, loadMeta, ask, retry, newConversation, clearContext } = useAppStore();
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => { void loadMeta(); }, [loadMeta]);
  const last = turns[turns.length - 1];
  useEffect(() => { if (turns.length > 0) endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns.length, last?.status]);

  if (turns.length === 0) {
    return (
      <div className="mx-auto flex min-h-full max-w-3xl flex-col justify-center px-4 py-8 md:px-6">
        <div className="mb-5"><ModeBadge health={health} error={healthError} /></div>
        <h1 className="text-2xl font-semibold text-slate-900 md:text-3xl">Ask a question about the retail data</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
          QueryLens turns a business question into read-only SQL, runs it on the retail database, and shows the result beside the SQL, the
          interpretation it used and the checks it ran. Review the interpretation before relying on a number.
        </p>
        <div className="mt-5 space-y-2">
          <ContextChips chips={chips} onClear={() => void clearContext()} error={contextError} />
          <Composer hero onSend={(q) => void ask(q)} disabled={busy} />
        </div>
        {suggestions.length > 0 && (
          <section className="mt-6" aria-label="Suggested business questions">
            <h2 className="label-xs mb-2">Suggested business questions</h2>
            <div className="grid gap-2 sm:grid-cols-2">
              {suggestions.map((s) => (
                <button key={s} className="rounded-md border border-slate-200 bg-white px-3 py-2.5 text-left text-sm text-slate-800 shadow-sm hover:border-accent-600 hover:bg-accent-50 disabled:opacity-50"
                  onClick={() => void ask(s)} disabled={busy}>{s}</button>
              ))}
            </div>
          </section>
        )}
        <ul className="mt-8 grid gap-3 border-t border-slate-200 pt-5 sm:grid-cols-3" aria-label="How QueryLens answers">
          {HOW.map(({ icon: Icon, title, text }) => (
            <li key={title} className="flex gap-2.5">
              <Icon size={16} className="mt-0.5 shrink-0 text-accent-700" aria-hidden="true" />
              <div><div className="text-sm font-semibold text-slate-900">{title}</div><p className="text-xs leading-relaxed text-slate-600">{text}</p></div>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <div className="mx-auto flex min-h-full max-w-5xl flex-col px-4 pt-4 md:px-6">
      <div className="flex flex-wrap items-center justify-between gap-2 pb-4">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-lg font-semibold text-slate-900">Ask Data</h1>
          <ModeBadge health={health} error={healthError} />
        </div>
        <button className="btn btn-sm" onClick={() => void newConversation()} disabled={busy}><MessageSquarePlus size={14} aria-hidden="true" /> New conversation</button>
      </div>

      <div className="flex-1 space-y-6">
        {turns.map((t) => <TurnView key={t.id} turn={t} onAsk={(q) => void ask(q)} onRetry={(id) => void retry(id)} />)}
        <div ref={endRef} />
      </div>

      <div className="sticky bottom-0 -mx-4 mt-6 space-y-2 border-t border-slate-200 bg-slate-50/95 px-4 pb-3 pt-3 backdrop-blur md:-mx-6 md:px-6">
        <ContextChips chips={chips} onClear={() => void clearContext()} error={contextError} />
        <Composer onSend={(q) => void ask(q)} disabled={busy} />
      </div>
    </div>
  );
}
