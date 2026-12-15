// MOCK transport: answers every /api endpoint from in-memory fixtures (see mockData.ts). Dev/demo only.
import type { AskResponse, AuditRecord, ContextChip, Digest, SavedQuestion, Schedule } from "../types/api";
import { ApiError } from "./errors";
import { getSessionId } from "./session";
import { EMPTY_CONTEXT, MOCK_HEALTH, MOCK_SUGGESTIONS, mockAsk } from "./mockData";
import { MOCK_EVAL, MOCK_METRICS, MOCK_SCHEMA, mockPreview } from "./mockSchema";

const state = {
  n: 0, saved: [] as SavedQuestion[], schedules: [] as Schedule[], digests: [] as Digest[], audit: [] as AuditRecord[],
  chips: [] as ContextChip[], nextId: 1, context: EMPTY_CONTEXT,
};

const delay = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const now = () => new Date().toISOString();

function recordAudit(r: AskResponse): void {
  state.audit.unshift({
    request_id: r.request_id, timestamp: now(), session_id: r.session_id, question: r.question, resolved_question: r.resolved_question,
    intent: null, sql: r.sql, validation_outcome: r.meta.validation, refusal_category: r.refusal_category, outcome: r.outcome,
    execution_status: r.outcome === "success" || r.outcome === "empty_result" ? "ok" : r.outcome === "timeout" ? "timeout" : "not_run",
    duration_ms: r.meta.duration_ms, row_count: r.meta.row_count, truncated: r.meta.truncated, provider: null, model: null,
    error_category: r.outcome === "internal_error" ? "internal" : null, execution_mode: "demo_rules",
  });
}

export async function mockRequest<T>(method: string, path: string, body?: unknown): Promise<T> {
  await delay(path === "/api/ask" ? 1400 : 120);
  const url = new URL(path, "http://mock.local");
  const p = url.pathname;
  const out = (v: unknown): T => v as T;
  const b = (body ?? {}) as Record<string, unknown>;

  if (p === "/api/health") return out(MOCK_HEALTH);
  if (p === "/api/suggestions") return out({ questions: MOCK_SUGGESTIONS });
  if (p === "/api/ask") {
    const q = String(b.question ?? "");
    if (q.toLowerCase().includes("network")) throw new ApiError("network", "Cannot reach the QueryLens server (mock network failure).");
    if (q.toLowerCase().includes("429")) throw new ApiError("rate_limited", "Too many requests (mock).", 429, 20);
    if (b.reset_context) { state.context = EMPTY_CONTEXT; state.chips = []; }
    const r = mockAsk(q, getSessionId(), ++state.n);
    if (r.outcome === "success") { state.context = r.context; state.chips = r.context_chips; }
    recordAudit(r);
    return out(r);
  }
  if (p === "/api/context") return out({ context: state.context, chips: state.chips });
  if (p === "/api/context/reset") { state.context = EMPTY_CONTEXT; state.chips = []; return out({ context: EMPTY_CONTEXT, chips: [] }); }
  if (p === "/api/schema") return out(MOCK_SCHEMA);
  if (p.startsWith("/api/schema/preview/")) return out(mockPreview(decodeURIComponent(p.split("/").pop() ?? "")));
  if (p === "/api/metrics") return out(MOCK_METRICS);
  if (p === "/api/audit") {
    const status = url.searchParams.get("status"); const q = (url.searchParams.get("q") ?? "").toLowerCase();
    return out(state.audit.filter((a) => (!status || (STATUS_OUTCOMES[status] ?? []).includes(a.outcome))
      && (!q || a.question.toLowerCase().includes(q))));
  }
  if (p === "/api/evaluation") return out(MOCK_EVAL);

  if (p === "/api/saved" && method === "GET") return out(state.saved);
  if (p === "/api/saved" && method === "POST") {
    const s: SavedQuestion = { id: state.nextId++, session_id: getSessionId(), question: String(b.question), title: String(b.title || b.question).slice(0, 120),
      folder: String(b.folder || "General"), created_at: now(), last_run_at: null };
    state.saved.push(s);
    return out(s);
  }
  const sm = p.match(/^\/api\/saved\/(\d+)(\/run)?$/);
  if (sm) {
    const id = Number(sm[1]); const s = state.saved.find((x) => x.id === id);
    if (!s) throw new ApiError("http", "Saved question not found", 404);
    if (sm[2]) { s.last_run_at = now(); return out(mockAsk(s.question, getSessionId(), ++state.n)); }
    if (method === "DELETE") { state.saved = state.saved.filter((x) => x.id !== id); return out({ ok: true }); }
    if (method === "PATCH") { if (b.folder) s.folder = String(b.folder); if (b.title) s.title = String(b.title); return out(s); }
  }
  if (p === "/api/schedules" && method === "GET") return out(state.schedules);
  if (p === "/api/schedules" && method === "POST") {
    const s: Schedule = { id: state.nextId++, session_id: getSessionId(), saved_question_id: Number(b.saved_question_id), frequency: b.frequency as Schedule["frequency"], created_at: now(), last_run_at: null, simulated: true };
    state.schedules.push(s);
    return out(s);
  }
  const sch = p.match(/^\/api\/schedules\/(\d+)(\/run)?$/);
  if (sch) {
    const id = Number(sch[1]); const s = state.schedules.find((x) => x.id === id);
    if (!s) throw new ApiError("http", "Schedule not found", 404);
    if (sch[2]) {
      const sq = state.saved.find((x) => x.id === s.saved_question_id);
      const r = mockAsk(sq?.question ?? "", getSessionId(), ++state.n);
      s.last_run_at = now();
      const d: Digest = { id: state.nextId++, schedule_id: id, session_id: getSessionId(), saved_question_id: s.saved_question_id, generated_at: now(), outcome: r.outcome,
        headline: r.explanation?.answer ?? r.message, row_count: r.meta.row_count, simulated: true };
      state.digests.unshift(d);
      return out(d);
    }
    if (method === "DELETE") { state.schedules = state.schedules.filter((x) => x.id !== id); return out({ ok: true }); }
  }
  if (p === "/api/digests") return out(state.digests);
  throw new ApiError("http", `MOCK: no fixture for ${method} ${p}`, 404);
}

// Mirrors the backend's status-filter -> outcomes mapping (audit/store.py).
const STATUS_OUTCOMES: Record<string, string[]> = {
  success: ["success"], refused: ["refused"], error: ["timeout", "provider_failure", "generation_failure", "internal_error"],
  clarification: ["clarification_required"], other: ["unsupported", "empty_result"],
};
