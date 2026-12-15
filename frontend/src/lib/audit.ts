import type { AuditRecord } from "../types/api";

export type AuditStatus = "" | "success" | "refused" | "error" | "clarification" | "other";

// Mirrors STATUS_OUTCOMES in backend/app/audit/store.py so counts match the server-side filter.
const GROUPS: Record<Exclude<AuditStatus, "">, string[]> = {
  success: ["success"],
  refused: ["refused"],
  error: ["timeout", "provider_failure", "generation_failure", "internal_error"],
  clarification: ["clarification_required"],
  other: ["unsupported", "empty_result"],
};

export function matchesStatus(r: AuditRecord, s: AuditStatus): boolean {
  return s === "" || GROUPS[s].includes(r.outcome);
}

export function countByStatus(rows: AuditRecord[]): Record<AuditStatus, number> {
  const c: Record<AuditStatus, number> = { "": rows.length, success: 0, refused: 0, error: 0, clarification: 0, other: 0 };
  for (const r of rows) for (const k of Object.keys(GROUPS) as Exclude<AuditStatus, "">[]) if (GROUPS[k].includes(r.outcome)) c[k]++;
  return c;
}

export function matchesQuery(r: AuditRecord, q: string): boolean {
  const s = q.trim().toLowerCase();
  if (!s) return true;
  return [r.question, r.resolved_question, r.sql].some((x) => (x ?? "").toLowerCase().includes(s));
}

/** Execution mode as shown in the audit log; a rule-based answer after an LLM failure is labelled as a fallback. */
export function modeOf(r: AuditRecord): string {
  if (r.execution_mode === "live_llm") return "Live LLM";
  return r.error_category?.endsWith("_fallback") ? "Demo fallback" : "Rule-based demo";
}
