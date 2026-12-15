import { Cpu, Sparkles, WifiOff } from "lucide-react";
import type { Health } from "../types/api";
import { Badge } from "./StatusBadge";

/** Honest execution-mode indicator driven only by GET /api/health. */
export default function ModeBadge({ health, error }: { health: Health | null; error: string | null }) {
  if (!health) {
    return error ? (
      <Badge tone="red" title={error}><WifiOff size={12} aria-hidden="true" /> Backend unreachable</Badge>
    ) : <Badge>Checking connection…</Badge>;
  }
  const live = health.execution_mode === "live_llm";
  return (
    <div className="flex flex-wrap items-center gap-2" aria-label="Connection and execution mode">
      <Badge tone={health.db_connected ? "green" : "red"} title={`Dataset ${health.dataset_version}`}>
        <span className={`h-1.5 w-1.5 rounded-full ${health.db_connected ? "bg-emerald-600" : "bg-red-600"}`} aria-hidden="true" />
        {health.db_connected ? "Database connected" : "Database disconnected"}
      </Badge>
      {live ? (
        <Badge tone="blue"><Sparkles size={12} aria-hidden="true" /> Live LLM: {health.provider ?? "unknown"}/{health.model ?? "unknown"}</Badge>
      ) : (
        <Badge tone="amber"><Cpu size={12} aria-hidden="true" /> Demo mode - rule-based planner, no LLM</Badge>
      )}
      {health.status === "degraded" && <Badge tone="red">Degraded</Badge>}
    </div>
  );
}
