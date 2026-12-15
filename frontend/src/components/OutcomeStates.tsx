import { useState } from "react";
import { AlertTriangle, Ban, Clock, HelpCircle, Inbox, ServerCrash, ShieldAlert, WifiOff } from "lucide-react";
import type { AskResponse } from "../types/api";
import EmptyState from "./EmptyState";
import { humanize } from "../lib/format";

interface Props { r: AskResponse; onAsk: (q: string) => void; onRetry?: () => void }

function Suggestions({ items, onAsk, label = "Try instead" }: { items: string[]; onAsk: (q: string) => void; label?: string }) {
  if (!items.length) return null;
  return (
    <div className="mt-3 flex flex-wrap justify-center gap-2" aria-label={label}>
      {items.map((s) => <button key={s} className="btn btn-sm" onClick={() => onAsk(s)}>{s}</button>)}
    </div>
  );
}

function Clarification({ r, onAsk }: Props) {
  const [reply, setReply] = useState("");
  const q = r.clarification_question ?? r.message;
  return (
    <EmptyState tone="warn" icon={<HelpCircle size={28} />} title="One detail needed">
      <p className="text-base font-medium text-slate-900">{q}</p>
      <Suggestions items={r.suggestions} onAsk={onAsk} label="Quick replies" />
      <form className="mx-auto mt-3 flex max-w-md gap-2" onSubmit={(e) => { e.preventDefault(); if (reply.trim()) onAsk(`${r.question} - ${reply.trim()}`.slice(0, 500)); }}>
        <label className="sr-only" htmlFor={`cl-${r.request_id}`}>Your clarification</label>
        <input id={`cl-${r.request_id}`} className="input" value={reply} onChange={(e) => setReply(e.target.value)} placeholder="Type a clarification…" />
        <button className="btn btn-primary" type="submit" disabled={!reply.trim()}>Re-ask</button>
      </form>
    </EmptyState>
  );
}

export default function OutcomeState(props: Props) {
  const { r, onAsk, onRetry } = props;
  switch (r.outcome) {
    case "clarification_required": return <Clarification {...props} />;
    case "refused":
      return (
        <EmptyState tone="danger" icon={<ShieldAlert size={28} />} title="Request refused - QueryLens is read-only">
          <p>{r.message || "This request was blocked by the security gateway."} QueryLens can only run validated SELECT queries over approved views and tables; it never modifies data.</p>
          <p className="mt-2"><span className="font-semibold">Refusal category:</span> <code className="rounded bg-white px-1.5 py-0.5 text-xs">{r.refusal_category ?? "unspecified"}</code></p>
          <p className="mt-1 text-xs text-slate-600">This attempt was recorded in the Query Audit log (request {r.request_id}).</p>
          <Suggestions items={r.suggestions} onAsk={onAsk} />
        </EmptyState>
      );
    case "unsupported":
      return <EmptyState tone="warn" icon={<Ban size={28} />} title="Not supported by this dataset"><p>{r.message}</p><Suggestions items={r.suggestions} onAsk={onAsk} /></EmptyState>;
    case "timeout":
      return <EmptyState tone="warn" icon={<Clock size={28} />} title="Query timed out"><p>{r.message}</p><p className="mt-1 text-xs">Time limit: {r.meta.timeout_s} s. Try narrowing the period or adding a filter.</p><Suggestions items={r.suggestions} onAsk={onAsk} /></EmptyState>;
    case "provider_failure":
      return <EmptyState tone="danger" icon={<ServerCrash size={28} />} title="The language model provider failed" action={onRetry && <button className="btn btn-primary" onClick={onRetry}>Retry</button>}><p>{r.message}</p></EmptyState>;
    case "generation_failure":
      return <EmptyState tone="danger" icon={<AlertTriangle size={28} />} title="Could not generate a valid query" action={onRetry && <button className="btn" onClick={onRetry}>Retry</button>}><p>{r.message}</p><Suggestions items={r.suggestions} onAsk={onAsk} /></EmptyState>;
    case "internal_error":
      return <EmptyState tone="danger" icon={<ServerCrash size={28} />} title="Internal error" action={onRetry && <button className="btn" onClick={onRetry}>Retry</button>}><p>{r.message}</p><p className="mt-1 text-xs">Request {r.request_id}</p></EmptyState>;
    case "empty_result":
      return <EmptyState tone="warn" icon={<Inbox size={28} />} title="No rows matched"><p>{r.message || "The query ran but returned no rows."}</p></EmptyState>;
    default:
      return <EmptyState tone="warn" title={humanize(r.outcome)}><p>{r.message}</p></EmptyState>;
  }
}

/** Transport-level failures (no AskResponse): fetch error, 429, non-2xx. */
export function TransportError({ kind, message, retryAfterS, onRetry }: { kind: string; message: string; retryAfterS: number | null; onRetry?: () => void }) {
  const limited = kind === "rate_limited";
  return (
    <EmptyState tone={limited ? "warn" : "danger"} icon={limited ? <Clock size={28} /> : <WifiOff size={28} />}
      title={limited ? "Too many requests" : kind === "network" ? "Network error" : "Request failed"}
      action={onRetry && <button className="btn btn-primary" onClick={onRetry}>Retry</button>}>
      <p>{message}</p>
      {limited && retryAfterS ? <p className="mt-1 text-xs">Please wait about {retryAfterS} seconds before retrying.</p> : null}
    </EmptyState>
  );
}
