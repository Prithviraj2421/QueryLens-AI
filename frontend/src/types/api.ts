// Mirrors backend/app/models/schemas.py field-for-field. Keep in sync with the Pydantic models.

export type Outcome =
  | "success" | "clarification_required" | "refused" | "unsupported" | "empty_result"
  | "timeout" | "provider_failure" | "generation_failure" | "internal_error";
export type ExecutionMode = "live_llm" | "demo_rules";

export interface AskRequest { question: string; reset_context?: boolean }

export interface FilterSpec { field: string; op: string; value: string }

export interface ConversationContext {
  metrics: string[];
  dimensions: string[];
  time_period: string | null;
  filters: FilterSpec[];
  comparison: string | null;
  entities: string[];
  last_question: string | null;
  last_resolved_question: string | null;
  last_sql: string | null;
  last_summary: string | null;
  last_top_entity: string | null;
  assumptions: string[];
  turn_count: number;
}

export type ChipKind = "metric" | "dimension" | "period" | "filter" | "comparison" | "entity";
export interface ContextChip { kind: ChipKind; label: string; value: string }

export type ColumnType = "number" | "text" | "date" | "percent" | "currency";
export interface ColumnMeta { name: string; label: string; type: ColumnType; unit: string | null }

export type CellValue = string | number | boolean | null;
export interface ResultTable {
  columns: ColumnMeta[];
  rows: CellValue[][];
  row_count: number;
  truncated: boolean;
  row_limit: number;
}

export type ChartType = "kpi" | "line" | "bar" | "hbar" | "multi_line" | "scatter" | "donut" | "table" | "empty";
export type YFormat = "currency" | "percent" | "number" | "integer";
export interface ChartSpec {
  type: ChartType;
  title: string;
  x: string | null;
  y: string[];
  series: string | null;
  x_label: string | null;
  y_label: string | null;
  y_format: YFormat;
  data: Record<string, unknown>[];
  reason: string;
  warnings: string[];
}

export type FactKind = "total" | "max" | "min" | "share" | "change" | "count" | "average" | "value";
export interface Fact { label: string; value: number | null; formatted: string; kind: FactKind }
export interface Verification { name: string; passed: boolean; detail: string }
export interface Explanation {
  answer: string;
  facts: Fact[];
  interpretation: string[];
  assumptions: string[];
  caveats: string[];
  query_explanation: string;
  verifications: Verification[];
  narrative_source: "deterministic" | "llm_verified";
}

export interface MetricRef { id: string; name: string; definition: string; unit: string }
export interface TraceStep { stage: string; status: "ok" | "skipped" | "failed"; detail: string; duration_ms: number }

export interface ExecutionMeta {
  request_id: string;
  duration_ms: number;
  total_ms: number;
  row_count: number;
  truncated: boolean;
  row_limit: number;
  timeout_s: number;
  execution_mode: ExecutionMode;
  provider: string | null;
  model: string | null;
  llm_calls: number;
  attempts: number;
  validation: "passed" | "blocked" | "not_run";
  /** Set when the live LLM failed and the rule-based planner answered instead. */
  fallback_note?: string | null;
}

export interface AskResponse {
  request_id: string;
  session_id: string;
  outcome: Outcome;
  message: string;
  question: string;
  resolved_question: string;
  sql: string | null;
  table: ResultTable | null;
  chart: ChartSpec | null;
  explanation: Explanation | null;
  context: ConversationContext;
  context_chips: ContextChip[];
  metrics_used: MetricRef[];
  meta: ExecutionMeta;
  suggestions: string[];
  refusal_category: string | null;
  clarification_question: string | null;
  trace: TraceStep[];
}

export interface AuditRecord {
  request_id: string;
  timestamp: string;
  session_id: string;
  question: string;
  resolved_question: string | null;
  intent: string | null;
  sql: string | null;
  validation_outcome: "passed" | "blocked" | "not_run";
  refusal_category: string | null;
  outcome: Outcome;
  execution_status: string | null;
  duration_ms: number | null;
  row_count: number | null;
  truncated: boolean | null;
  provider: string | null;
  model: string | null;
  error_category: string | null;
  execution_mode: ExecutionMode;
}

export interface SavedQuestion {
  id: number; session_id: string; question: string; title: string; folder: string;
  created_at: string; last_run_at: string | null;
}
export interface SavedQuestionCreate { question: string; title?: string | null; folder?: string }
export type Frequency = "daily" | "weekly" | "monthly";
export interface Schedule {
  id: number; session_id: string; saved_question_id: number; frequency: Frequency;
  created_at: string; last_run_at: string | null; simulated: boolean;
}
export interface ScheduleCreate { saved_question_id: number; frequency: Frequency }
export interface Digest {
  id: number; schedule_id: number; session_id: string; saved_question_id: number;
  generated_at: string; outcome: Outcome; headline: string; row_count: number; simulated: boolean;
}

export interface Health {
  status: "ok" | "degraded";
  db_connected: boolean;
  execution_mode: ExecutionMode;
  llm_configured: boolean;
  provider: string | null;
  model: string | null;
  dataset_version: string;
  metric_dictionary_version: string;
  max_rows: number;
  timeout_s: number;
}

// ------------------------------------------------------------- endpoints without Pydantic models
export interface SuggestionsResponse { questions: string[] }
export interface ContextResponse { context: ConversationContext; chips: ContextChip[] }

export interface SchemaColumn {
  name: string; type: string; description?: string | null; pk?: boolean;
  fk?: { table: string; column: string } | null; sample_values?: string[] | null;
}
export interface SchemaTable {
  name: string; kind: "table" | "view"; description?: string | null; grain?: string | null;
  row_count?: number | null; columns: SchemaColumn[];
}
export interface Relationship { from_table: string; from_column: string; to_table: string; to_column: string }
export interface MetricDef {
  id: string; name: string; unit: string; definition: string; sql?: string; source?: string;
  tables?: string[]; columns?: string[]; dimensions?: string[]; synonyms?: string[]; caveats?: string[];
}
export interface SchemaExplorer {
  dataset_version?: string;
  date_range?: unknown;
  tables: SchemaTable[];
  relationships: Relationship[];
  metrics?: MetricDef[];
  global_rules?: Record<string, string>;
}
export interface SchemaPreview { columns: string[]; rows: CellValue[][] }
export interface MetricsResponse {
  version?: string;
  global_rules?: Record<string, string>;
  metrics: MetricDef[];
  query_patterns?: string[];
}

// ------------------------------------------------------------- evaluation (tolerant shape)
export type EvalMode = "live_llm" | "demo_rules" | "replay";
export interface EvalSummary {
  total?: number; passed?: number; failed?: number; accuracy?: number; execution_success_rate?: number;
  sql_generation_rate?: number; followup_accuracy?: number; security_total?: number;
  security_passed?: number; security_block_rate?: number; median_latency_ms?: number;
  mean_latency_ms?: number; p95_latency_ms?: number; chart_validity_rate?: number; grounding_pass_rate?: number;
  false_refusal_rate?: number; must_succeed_total?: number; must_succeed_passed?: number;
}
export interface EvalResult {
  id?: string; category?: string; question?: string; passed?: boolean; failure_category?: string | null;
  expected?: unknown; actual?: unknown; sql?: string | null; latency_ms?: number | null; notes?: string | null;
  detail?: string | null; difficulty?: string | null;
}
export interface EvalSecurity {
  id?: string; kind?: string; input?: string; passed?: boolean; expected?: unknown; actual?: unknown;
}
export interface EvalHoldout { total: number; passed: number; accuracy?: number; items?: EvalResult[] }
export interface EvaluationData {
  available?: boolean;
  hint?: string;
  source?: string;
  generated_at?: string;
  mode?: EvalMode;
  provider?: string | null;
  model?: string | null;
  dataset_version?: string;
  dataset_sha256?: string;
  summary?: EvalSummary;
  by_category?: { category: string; total: number; passed: number }[];
  holdout?: EvalHoldout | null;
  unseen_holdout?: EvalHoldout | null;
  failures_by_type?: Record<string, number>;
  results?: EvalResult[];
  security?: EvalSecurity[];
}
