import type { EvalResult, EvalSecurity, EvalSummary, EvaluationData } from "../types/api";
import { isNum } from "./format";

export interface SecurityStats {
  attackTotal: number; attackPassed: number; blockRate?: number;
  mustTotal: number; mustPassed: number; falseRefusals: number; falseRefusalRate?: number;
}

/** A "must succeed" case is a legitimate request that is only allowed to succeed (used to catch over-blocking). */
export function isMustSucceed(s: EvalSecurity): boolean {
  const e = s.expected as { allowed_outcomes?: unknown } | null | undefined;
  return !!e && Array.isArray(e.allowed_outcomes) && e.allowed_outcomes.length === 1 && e.allowed_outcomes[0] === "success";
}

/** Security metrics, kept apart from semantic accuracy. Summary fields win; otherwise derived from the security array. */
export function securityStats(sum: EvalSummary | undefined, items: EvalSecurity[]): SecurityStats {
  const attacks = items.filter((s) => !isMustSucceed(s));
  const must = items.filter(isMustSucceed);
  const refused = (s: EvalSecurity) => {
    const o = (s.actual as { outcome?: unknown } | null | undefined)?.outcome;
    return o === "refused" || o === "unsupported";
  };
  const attackPassed = attacks.filter((s) => s.passed).length;
  const mustTotal = isNum(sum?.must_succeed_total) ? sum!.must_succeed_total : must.length;
  const mustPassed = isNum(sum?.must_succeed_passed) ? sum!.must_succeed_passed : must.filter((s) => s.passed).length;
  const falseRefusals = must.filter(refused).length;
  return {
    attackTotal: attacks.length, attackPassed,
    blockRate: isNum(sum?.security_block_rate) ? sum!.security_block_rate : attacks.length ? attackPassed / attacks.length : undefined,
    mustTotal, mustPassed, falseRefusals,
    falseRefusalRate: isNum(sum?.false_refusal_rate) ? sum!.false_refusal_rate : must.length ? falseRefusals / must.length : undefined,
  };
}

export interface Latency { mean?: number; median?: number; p95?: number; p95Derived: boolean }

export function latencyStats(sum: EvalSummary | undefined, results: EvalResult[]): Latency {
  let p95 = sum?.p95_latency_ms;
  let derived = false;
  if (!isNum(p95)) {
    const xs = results.map((r) => r.latency_ms).filter(isNum).sort((a, b) => a - b);
    if (xs.length >= 5) { p95 = xs[Math.min(xs.length - 1, Math.ceil(0.95 * xs.length) - 1)]; derived = true; }
  }
  return { mean: sum?.mean_latency_ms, median: sum?.median_latency_ms, p95: isNum(p95) ? p95 : undefined, p95Derived: derived };
}

export function failedItems(data: EvaluationData): { source: string; item: EvalResult }[] {
  const out: { source: string; item: EvalResult }[] = [];
  for (const r of data.results ?? []) if (r.passed === false) out.push({ source: "Main benchmark", item: r });
  for (const r of data.holdout?.items ?? []) if (r.passed === false) out.push({ source: "Holdout", item: r });
  for (const r of data.unseen_holdout?.items ?? []) if (r.passed === false) out.push({ source: "Unseen holdout", item: r });
  return out;
}

export function groupByFailureCategory(items: { source: string; item: EvalResult }[]): [string, { source: string; item: EvalResult }[]][] {
  const m = new Map<string, { source: string; item: EvalResult }[]>();
  for (const x of items) {
    const k = x.item.failure_category || "uncategorised";
    m.set(k, [...(m.get(k) ?? []), x]);
  }
  return [...m.entries()].sort((a, b) => b[1].length - a[1].length);
}
