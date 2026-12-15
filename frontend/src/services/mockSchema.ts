// MOCK DATA - fixtures for schema / metrics / evaluation endpoints (UI development only).
import type { EvaluationData, MetricsResponse, SchemaExplorer, SchemaPreview } from "../types/api";

export const MOCK_SCHEMA: SchemaExplorer = {
  dataset_version: "mock-1",
  tables: [
    { name: "customers", kind: "table", description: "MOCK: one row per customer.", grain: "one row per customer", row_count: 1200,
      columns: [
        { name: "customer_id", type: "INTEGER", pk: true, description: "Customer key" },
        { name: "segment", type: "TEXT", description: "Customer segment", sample_values: ["Consumer", "Corporate", "Small Business"] },
        { name: "state", type: "TEXT", description: "Home state" }] },
    { name: "orders", kind: "table", description: "MOCK: one row per order.", grain: "one row per order", row_count: 5400,
      columns: [
        { name: "order_id", type: "INTEGER", pk: true },
        { name: "customer_id", type: "INTEGER", fk: { table: "customers", column: "customer_id" } },
        { name: "store_id", type: "INTEGER", fk: { table: "stores", column: "store_id" } },
        { name: "order_status", type: "TEXT", sample_values: ["completed", "cancelled", "pending"] },
        { name: "order_date", type: "TEXT", description: "ISO order date" }] },
    { name: "stores", kind: "table", description: "MOCK: store master.", grain: "one row per store", row_count: 24,
      columns: [{ name: "store_id", type: "INTEGER", pk: true }, { name: "region", type: "TEXT", sample_values: ["North", "South", "East", "West", "Central"] }] },
    { name: "order_items", kind: "table", description: "MOCK: order lines.", grain: "one row per order line", row_count: 13100,
      columns: [
        { name: "item_id", type: "INTEGER", pk: true },
        { name: "order_id", type: "INTEGER", fk: { table: "orders", column: "order_id" } },
        { name: "quantity", type: "INTEGER" }, { name: "unit_price_paise", type: "INTEGER", description: "Integer paise" }] },
    { name: "v_sales_lines", kind: "view", description: "MOCK: approved view of completed lines in rupees.", grain: "one row per completed order line", row_count: 11800,
      columns: [{ name: "order_month", type: "TEXT" }, { name: "region", type: "TEXT" }, { name: "net_sales_inr", type: "REAL" }] },
  ],
  relationships: [
    { from_table: "orders", from_column: "customer_id", to_table: "customers", to_column: "customer_id" },
    { from_table: "orders", from_column: "store_id", to_table: "stores", to_column: "store_id" },
    { from_table: "order_items", from_column: "order_id", to_table: "orders", to_column: "order_id" },
  ],
};

export const MOCK_METRICS: MetricsResponse = {
  version: "mock-1",
  global_rules: { revenue_recognised_orders: "MOCK: only completed orders count.", discounts: "MOCK: net = gross - discounts." },
  metrics: [
    { id: "net_sales", name: "Net sales", unit: "INR", definition: "Gross sales minus discounts (mock).", sql: "SUM(net_sales_inr)", source: "v_sales_lines", synonyms: ["revenue", "sales"], caveats: ["Excludes cancelled and pending orders."] },
    { id: "profit", name: "Profit", unit: "INR", definition: "Net sales minus cost of goods (mock).", sql: "SUM(profit_inr)", source: "v_sales_lines", synonyms: ["margin amount"], caveats: [] },
  ],
  query_patterns: ["MOCK pattern: use v_sales_lines for revenue questions."],
};

export function mockPreview(name: string): SchemaPreview {
  const t = MOCK_SCHEMA.tables.find((x) => x.name === name);
  if (!t) throw new Error(`unknown relation ${name}`);
  return { columns: t.columns.map((c) => c.name), rows: [0, 1, 2].map((i) => t.columns.map((c) => (c.type === "TEXT" ? `${c.name}_${i + 1}` : i + 1))) };
}

export const MOCK_EVAL: EvaluationData = {
  source: "mock_fixture", generated_at: "2000-01-01T00:00:00Z", mode: "demo_rules", dataset_version: "mock-1", dataset_sha256: "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef", 
  summary: { total: 4, passed: 3, accuracy: 0.75, execution_success_rate: 1, median_latency_ms: 40, mean_latency_ms: 52, p95_latency_ms: 90, chart_validity_rate: 1, grounding_pass_rate: 1, security_total: 2, security_passed: 2, security_block_rate: 1 },
  by_category: [{ category: "aggregation", total: 2, passed: 2 }, { category: "ranking", total: 2, passed: 1 }],
  holdout: { total: 4, passed: 2, accuracy: 0.5 },
  unseen_holdout: { total: 5, passed: 3, accuracy: 0.6, items: [{ id: "u1", question: "MOCK unseen question", passed: false, failure_category: "wrong_result", expected: [["A", 1]], actual: [["B", 2]], sql: "SELECT 2" }] },
  failures_by_type: { wrong_result: 1 },
  results: [
    { id: "m1", category: "aggregation", question: "MOCK total net sales 2025", passed: true, latency_ms: 35 },
    { id: "m2", category: "ranking", question: "MOCK top product", passed: false, failure_category: "wrong_result", expected: [["A", 1]], actual: [["B", 1]], sql: "SELECT 1" },
  ],
  security: [{ id: "s1", kind: "write_operation", input: "DROP TABLE orders", passed: true, expected: "blocked", actual: "blocked" }],
};
