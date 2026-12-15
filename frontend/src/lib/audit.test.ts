import { describe, expect, it } from "vitest";
import type { AuditRecord } from "../types/api";
import { countByStatus, matchesQuery, matchesStatus, modeOf } from "./audit";

const rec = (o: Partial<AuditRecord>): AuditRecord => ({
  request_id: "r", timestamp: "2026-01-01T00:00:00Z", session_id: "s", question: "q", resolved_question: null, intent: null, sql: null,
  validation_outcome: "passed", refusal_category: null, outcome: "success", execution_status: "ok", duration_ms: 1, row_count: 1, truncated: false,
  provider: null, model: null, error_category: null, execution_mode: "demo_rules", ...o,
});

describe("audit helpers", () => {
  const rows = [rec({}), rec({ outcome: "refused" }), rec({ outcome: "timeout" }), rec({ outcome: "provider_failure" }), rec({ outcome: "clarification_required" }), rec({ outcome: "empty_result" })];
  it("counts match the server-side status groups", () => {
    expect(countByStatus(rows)).toEqual({ "": 6, success: 1, refused: 1, error: 2, clarification: 1, other: 1 });
    expect(rows.filter((r) => matchesStatus(r, "error"))).toHaveLength(2);
  });
  it("searches question, resolved question and SQL", () => {
    expect(matchesQuery(rec({ sql: "SELECT region FROM v_orders" }), "V_ORDERS")).toBe(true);
    expect(matchesQuery(rec({ question: "abc" }), "zzz")).toBe(false);
  });
  it("labels demo fallback and live mode distinctly", () => {
    expect(modeOf(rec({ execution_mode: "live_llm" }))).toBe("Live LLM");
    expect(modeOf(rec({ error_category: "provider_quota_fallback" }))).toBe("Demo fallback");
    expect(modeOf(rec({}))).toBe("Rule-based demo");
  });
});
