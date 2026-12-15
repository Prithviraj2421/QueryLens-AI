// ============================================================================================
// MOCK DATA - FIXTURES FOR UI DEVELOPMENT ONLY. Nothing here comes from the real database or
// the real backend. These are served only when ?mock=1 / VITE_MOCK=1 is set, and the UI shows
// a permanent "MOCK DATA" banner in that mode.
// ============================================================================================
import type {
  AskResponse, ChartSpec, ColumnMeta, ConversationContext, ContextChip, Explanation, ExecutionMeta,
  Health, MetricRef, Outcome, ResultTable, TraceStep, CellValue,
} from "../types/api";

export const MOCK_HEALTH: Health = {
  status: "ok", db_connected: true, execution_mode: "demo_rules", llm_configured: false,
  provider: null, model: null, dataset_version: "mock-1", metric_dictionary_version: "mock-1",
  max_rows: 500, timeout_s: 3,
};

export const MOCK_SUGGESTIONS = [
  "What was total net sales in 2025?",
  "Show monthly net sales trend for 2025",
  "Which region has the highest profit?",
  "Show sales share by category",
  "Top 5 products by revenue",
];

export const EMPTY_CONTEXT: ConversationContext = {
  metrics: [], dimensions: [], time_period: null, filters: [], comparison: null, entities: [],
  last_question: null, last_resolved_question: null, last_sql: null, last_summary: null,
  last_top_entity: null, assumptions: [], turn_count: 0,
};

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHLY = [4120000, 3890000, 4410000, 4630000, 4980000, 5120000, 4870000, 5340000, 5610000, 6020000, 7240000, 7810000];
const REGIONS: [string, number][] = [["West", 18420000], ["South", 15610000], ["North", 13280000], ["East", 9740000], ["Central", 4930000]];
const CATEGORIES: [string, number][] = [["Electronics", 24100000], ["Apparel", 14300000], ["Home", 11800000], ["Grocery", 9200000], ["Beauty", 6100000]];

const col = (name: string, label: string, type: ColumnMeta["type"], unit: string | null = null): ColumnMeta => ({ name, label, type, unit });
const sum = (xs: number[]): number => xs.reduce((a, b) => a + b, 0);
const inr = (n: number): string => `₹${new Intl.NumberFormat("en-IN").format(Math.round(n))}`;

function tableOf(columns: ColumnMeta[], rows: CellValue[][]): ResultTable {
  return { columns, rows, row_count: rows.length, truncated: false, row_limit: 500 };
}

function meta(id: string, extra: Partial<ExecutionMeta> = {}): ExecutionMeta {
  return {
    request_id: id, duration_ms: 12.4, total_ms: 48.9, row_count: 0, truncated: false, row_limit: 500, timeout_s: 3,
    execution_mode: "demo_rules", provider: null, model: null, llm_calls: 0, attempts: 1, validation: "passed", ...extra,
  };
}

const TRACE: TraceStep[] = [
  { stage: "plan", status: "ok", detail: "MOCK rule-based plan", duration_ms: 3.1 },
  { stage: "sql_validation", status: "ok", detail: "read-only SELECT over: v_sales_lines", duration_ms: 1.2 },
  { stage: "execute", status: "ok", detail: "MOCK execution", duration_ms: 12.4 },
  { stage: "explain", status: "ok", detail: "MOCK explanation", duration_ms: 2.0 },
];

function explanation(answer: string, facts: Explanation["facts"]): Explanation {
  return {
    answer, facts,
    interpretation: ["MOCK interpretation: values are descriptive only and make no causal claim."],
    assumptions: ["Completed orders only (mock)."],
    caveats: ["This is mock data for UI development."],
    query_explanation: "MOCK: aggregates completed order lines from the approved sales view.",
    verifications: [
      { name: "numeric_claims_grounded", passed: true, detail: "MOCK check passed" },
      { name: "chart_matches_table", passed: true, detail: "MOCK check passed" },
    ],
    narrative_source: "deterministic",
  };
}

const METRIC_NET: MetricRef = { id: "net_sales", name: "Net sales", unit: "INR", definition: "Gross sales minus discounts (mock copy of the definition)." };

function chip(kind: ContextChip["kind"], label: string, value: string): ContextChip { return { kind, label, value }; }

/** Build a mock AskResponse for a given question. Branch keywords let each outcome be exercised from the UI. */
export function mockAsk(question: string, session: string, n: number): AskResponse {
  const q = question.toLowerCase();
  const id = `mock-req-${String(n).padStart(4, "0")}`;
  const ctx = (patch: Partial<ConversationContext>): ConversationContext => ({ ...EMPTY_CONTEXT, last_question: question, turn_count: n, ...patch });
  const base = (outcome: Outcome, extra: Partial<AskResponse> = {}): AskResponse => ({
    request_id: id, session_id: session, outcome, message: "", question, resolved_question: question, sql: null, table: null,
    chart: null, explanation: null, context: ctx({}), context_chips: [], metrics_used: [], meta: meta(id, { validation: "not_run", attempts: 0 }),
    suggestions: [], refusal_category: null, clarification_question: null, trace: [], ...extra,
  });

  if (/\b(drop|delete|update|insert|truncate|alter)\b/.test(q)) {
    return base("refused", {
      message: "QueryLens is read-only. It cannot modify data.", refusal_category: "write_operation",
      meta: meta(id, { validation: "blocked", attempts: 1 }),
      trace: [{ stage: "sql_validation", status: "failed", detail: "MOCK blocked: write_operation", duration_ms: 0.8 }],
      suggestions: MOCK_SUGGESTIONS.slice(0, 2),
    });
  }
  if (q.includes("clarify") || q.includes("best")) {
    return base("clarification_required", {
      message: "I need one detail to answer this.", clarification_question: "Do you mean best by net sales or by profit?",
      suggestions: ["Best region by net sales", "Best region by profit"],
    });
  }
  if (q.includes("weather") || q.includes("unsupported")) {
    return base("unsupported", { message: "This question is outside what the retail dataset can answer (no weather data).", suggestions: MOCK_SUGGESTIONS.slice(0, 3) });
  }
  if (q.includes("empty") || q.includes("2019")) {
    const t = tableOf([col("region", "Region", "text"), col("net_sales", "Net sales", "currency", "INR")], []);
    return base("empty_result", {
      message: "The query ran successfully but returned no rows for these filters.", table: t,
      chart: { type: "empty", title: "No data", x: null, y: [], series: null, x_label: null, y_label: null, y_format: "number", data: [], reason: "Result has no rows", warnings: [] },
      sql: "SELECT region, SUM(net_sales_inr) AS net_sales FROM v_sales_lines WHERE order_year = 2019 GROUP BY region",
      meta: meta(id, { row_count: 0 }), trace: TRACE, suggestions: MOCK_SUGGESTIONS.slice(0, 2),
    });
  }
  if (q.includes("timeout") || q.includes("slow")) return base("timeout", { message: "The query exceeded the 3 second time limit and was stopped.", meta: meta(id, { duration_ms: 3000 }), suggestions: ["Show net sales by region"] });
  if (q.includes("quota")) return base("provider_failure", { message: "The language model provider quota is exhausted (mock). Please retry later." });
  if (q.includes("provider")) return base("provider_failure", { message: "The language model provider is currently unavailable. Please retry." });
  if (q.includes("internal") || q.includes("crash")) return base("internal_error", { message: "Something went wrong on our side. The incident was logged." });

  // ---- success variants
  let chart: ChartSpec; let table: ResultTable; let sql: string; let expl: Explanation; let chips: ContextChip[];
  const common = { x_label: null, y_label: null, series: null, warnings: [] as string[] };
  if (q.includes("share") || q.includes("distribution") || q.includes("donut")) {
    const total = sum(CATEGORIES.map((c) => c[1]));
    table = tableOf([col("category", "Category", "text"), col("net_sales", "Net sales", "currency", "INR")], CATEGORIES.map(([a, b]) => [a, b]));
    chart = { type: "donut", title: "Net sales share by category", x: "category", y: ["net_sales"], y_format: "currency", reason: "Part-to-whole with 5 categories", data: CATEGORIES.map(([category, net_sales]) => ({ category, net_sales })), ...common, x_label: "Category", y_label: "Net sales (INR)" };
    sql = "SELECT category, SUM(net_sales_inr) AS net_sales\nFROM v_sales_lines\nGROUP BY category\nORDER BY net_sales DESC";
    expl = explanation(`MOCK: ${CATEGORIES[0][0]} is the largest category at ${((CATEGORIES[0][1] / total) * 100).toFixed(1)}% of net sales.`, [
      { label: "Total net sales", value: total, formatted: inr(total), kind: "total" },
      { label: "Largest share", value: (CATEGORIES[0][1] / total) * 100, formatted: `${((CATEGORIES[0][1] / total) * 100).toFixed(1)}%`, kind: "share" }]);
    chips = [chip("metric", "Metric", "Net sales"), chip("dimension", "By", "category")];
  } else if (q.includes("trend") || q.includes("monthly") || q.includes("month")) {
    table = tableOf([col("order_month", "Month", "date"), col("net_sales", "Net sales", "currency", "INR")], MONTHS.map((_m, i) => [`2025-${String(i + 1).padStart(2, "0")}`, MONTHLY[i]]));
    chart = { type: "line", title: "Monthly net sales, 2025", x: "order_month", y: ["net_sales"], y_format: "currency", reason: "Date axis + one metric", data: MONTHS.map((_m, i) => ({ order_month: `2025-${String(i + 1).padStart(2, "0")}`, net_sales: MONTHLY[i] })), ...common, x_label: "Month", y_label: "Net sales (INR)" };
    sql = "SELECT order_month, SUM(net_sales_inr) AS net_sales\nFROM v_sales_lines\nWHERE order_year = 2025\nGROUP BY order_month\nORDER BY order_month";
    expl = explanation(`MOCK: Net sales rose from ${inr(MONTHLY[0])} in Jan to ${inr(MONTHLY[11])} in Dec 2025.`, [
      { label: "Total 2025", value: sum(MONTHLY), formatted: inr(sum(MONTHLY)), kind: "total" },
      { label: "Peak month", value: Math.max(...MONTHLY), formatted: inr(Math.max(...MONTHLY)), kind: "max" },
      { label: "Lowest month", value: Math.min(...MONTHLY), formatted: inr(Math.min(...MONTHLY)), kind: "min" }]);
    chips = [chip("metric", "Metric", "Net sales"), chip("period", "Period", "2025")];
  } else if (q.includes("total") || q.includes("kpi")) {
    const t = sum(MONTHLY);
    table = tableOf([col("net_sales", "Net sales", "currency", "INR")], [[t]]);
    chart = { type: "kpi", title: "Total net sales, 2025", x: null, y: ["net_sales"], y_format: "currency", reason: "Single value", data: [{ net_sales: t }], ...common };
    sql = "SELECT SUM(net_sales_inr) AS net_sales FROM v_sales_lines WHERE order_year = 2025";
    expl = explanation(`MOCK: Total net sales in 2025 were ${inr(t)}.`, [{ label: "Net sales 2025", value: t, formatted: inr(t), kind: "total" }]);
    chips = [chip("metric", "Metric", "Net sales"), chip("period", "Period", "2025")];
  } else if (q.includes("scatter")) {
    table = tableOf([col("region", "Region", "text"), col("units", "Units", "number", "units"), col("profit", "Profit", "currency", "INR")], REGIONS.map(([r, v], i) => [r, 1200 + i * 310, Math.round(v * 0.21)]));
    chart = { type: "scatter", title: "Units vs profit by region", x: "units", y: ["profit"], y_format: "currency", reason: "Two numeric columns", data: REGIONS.map(([region, v], i) => ({ region, units: 1200 + i * 310, profit: Math.round(v * 0.21) })), ...common, x_label: "Units", y_label: "Profit (INR)" };
    sql = "SELECT region, SUM(quantity) AS units, SUM(profit_inr) AS profit FROM v_sales_lines GROUP BY region";
    expl = explanation("MOCK: Units and profit are positively associated across regions.", [{ label: "Regions", value: 5, formatted: "5", kind: "count" }]);
    chips = [chip("dimension", "By", "region")];
  } else if (q.includes("multi") || q.includes("compare")) {
    const prev = MONTHLY.map((v) => Math.round(v * 0.88));
    table = tableOf([col("order_month", "Month", "text"), col("y2025", "2025", "currency", "INR"), col("y2024", "2024", "currency", "INR")], MONTHS.map((m, i) => [m, MONTHLY[i], prev[i]]));
    chart = { type: "multi_line", title: "Net sales 2025 vs 2024", x: "order_month", y: ["y2025", "y2024"], y_format: "currency", reason: "Two metrics over time", data: MONTHS.map((m, i) => ({ order_month: m, y2025: MONTHLY[i], y2024: prev[i] })), ...common, x_label: "Month", y_label: "Net sales (INR)" };
    sql = "SELECT order_month, ... FROM v_sales_lines GROUP BY order_month";
    expl = explanation("MOCK: 2025 ran above 2024 in every month.", [{ label: "Change vs 2024", value: 13.6, formatted: "+13.6%", kind: "change" }]);
    chips = [chip("metric", "Metric", "Net sales"), chip("comparison", "Compare", "vs 2024")];
  } else {
    // default: horizontal/vertical bar by region
    table = tableOf([col("region", "Region", "text"), col("net_sales", "Net sales", "currency", "INR"), col("margin_pct", "Margin", "percent", "%")], REGIONS.map(([r, v], i) => [r, v, 24.5 - i * 1.7]));
    chart = { type: "bar", title: "Net sales by region", x: "region", y: ["net_sales"], y_format: "currency", reason: "Categorical dimension + one metric", data: REGIONS.map(([region, net_sales]) => ({ region, net_sales })), ...common, x_label: "Region", y_label: "Net sales (INR)" };
    sql = "SELECT region, SUM(net_sales_inr) AS net_sales\nFROM v_sales_lines\nGROUP BY region\nORDER BY net_sales DESC";
    expl = explanation(`MOCK: ${REGIONS[0][0]} leads with ${inr(REGIONS[0][1])} in net sales.`, [
      { label: "Top region", value: REGIONS[0][1], formatted: `${REGIONS[0][0]} - ${inr(REGIONS[0][1])}`, kind: "max" },
      { label: "Total", value: sum(REGIONS.map((r) => r[1])), formatted: inr(sum(REGIONS.map((r) => r[1]))), kind: "total" }]);
    chips = [chip("metric", "Metric", "Net sales"), chip("dimension", "By", "region"), chip("entity", "Focus", REGIONS[0][0])];
  }
  const fallback = q.includes("fallback") ? { fallback_note: "The live LLM was unavailable (quota). This answer was produced by the rule-based demo planner, NOT by the LLM." } : {};
  const truncated = q.includes("truncat");
  if (truncated) table = { ...table, truncated: true };
  return base("success", {
    sql, table, chart, explanation: expl, context_chips: chips, metrics_used: [METRIC_NET],
    context: ctx({ metrics: ["net_sales"], last_sql: sql }), meta: meta(id, { row_count: table.row_count, truncated, ...fallback }), trace: TRACE,
    suggestions: ["Break this down by category", "Compare with previous year"],
  });
}
