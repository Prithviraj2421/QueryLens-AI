import type { AskResponse } from "../types/api";

export type CheckStatus = "pass" | "fail" | "warn";
export interface CheckItem { id: string; status: CheckStatus; title: string; detail: string }

export const CHECKS_DISCLAIMER =
  "These checks confirm safe execution and arithmetic consistency; they do not prove the question was interpreted correctly - review the SQL and resolved question.";

const ARITHMETIC = ["numeric_claims_grounded", "total_recomputed", "maximum_recomputed", "llm_narrative_numbers_grounded"];

/** Relations listed by the sql_validation trace step ("read-only SELECT over: a, b"), or [] when unavailable. */
export function approvedRelations(r: AskResponse): string[] {
  const step = r.trace.find((t) => t.stage === "sql_validation" && t.status === "ok");
  const m = step?.detail.match(/over:\s*(.+)$/i);
  return m ? m[1].split(",").map((s) => s.trim()).filter(Boolean) : [];
}

/**
 * Build the "Checks performed" list strictly from fields the backend returned:
 * meta.validation, the sql_validation trace step, explanation.verifications and truncation flags.
 * A check that was not reported is not listed, so nothing is implied that did not run.
 */
export function buildChecks(r: AskResponse): CheckItem[] {
  const out: CheckItem[] = [];
  const v = r.meta.validation;
  if (v === "passed") {
    out.push({ id: "policy", status: "pass", title: "Read-only policy passed", detail: "The SQL was validated as a single read-only SELECT before it was executed." });
    const rel = approvedRelations(r);
    out.push({ id: "relations", status: "pass", title: "Approved tables/views only", detail: rel.length ? `Relations used: ${rel.join(", ")}.` : "Only approved tables and views are referenced." });
  } else if (v === "blocked") {
    out.push({ id: "policy", status: "fail", title: "Read-only policy blocked the SQL", detail: "The SQL was rejected by the validator and was not executed." });
  }

  const verifs = r.explanation?.verifications ?? [];
  const arith = verifs.filter((x) => ARITHMETIC.includes(x.name));
  if (arith.length) {
    const ok = arith.every((x) => x.passed);
    out.push({
      id: "arithmetic", status: ok ? "pass" : "fail", title: "Arithmetic consistency",
      detail: (ok ? "Numbers in the answer match the returned results." : "Some numbers in the answer do not match the returned results.") + "\n" + arith.map((x) => x.detail).join("\n"),
    });
  }
  const chart = verifs.find((x) => x.name === "chart_matches_table");
  if (chart) out.push({ id: "chart", status: chart.passed ? "pass" : "fail", title: "Chart plots the returned rows", detail: chart.detail });
  for (const x of verifs) {
    if (ARITHMETIC.includes(x.name) || x.name === "chart_matches_table") continue;
    out.push({ id: `v-${x.name}`, status: x.passed ? "pass" : "fail", title: x.name.replace(/_/g, " "), detail: x.detail });
  }

  const truncated = r.meta.truncated || r.table?.truncated;
  if (truncated) {
    const n = r.table?.rows.length ?? r.meta.row_limit;
    out.push({ id: "truncated", status: "warn", title: `Result truncated to ${n.toLocaleString("en-IN")} rows`, detail: `More rows matched than the ${r.meta.row_limit.toLocaleString("en-IN")}-row limit allows; totals and charts reflect only the returned rows.` });
  }
  return out;
}
