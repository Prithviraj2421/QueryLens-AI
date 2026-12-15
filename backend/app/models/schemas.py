"""Pydantic contracts shared by the API, the agent pipeline and (mirrored in TypeScript) the frontend.

These models are the SINGLE source of truth for request/response shapes. Frontend types in
frontend/src/types/api.ts mirror them field-for-field.
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

Outcome = Literal[
    "success", "clarification_required", "refused", "unsupported", "empty_result",
    "timeout", "provider_failure", "generation_failure", "internal_error",
]
ExecutionMode = Literal["live_llm", "demo_rules"]


# ----------------------------------------------------------------------------- request
class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    reset_context: bool = False           # start a new topic before answering


# ----------------------------------------------------------------------------- context
class FilterSpec(BaseModel):
    field: str            # e.g. "category", "region", "channel", "customer_segment", "order_year"
    op: str = "="         # "=", "!=", "in", ">", "<", "between"
    value: str            # display value, e.g. "Electronics"


class ConversationContext(BaseModel):
    """Compact structured memory of the analytical conversation (NOT raw chat history)."""
    metrics: list[str] = []               # metric ids from the business dictionary
    dimensions: list[str] = []            # grouping dimensions, e.g. ["region"]
    time_period: Optional[str] = None     # e.g. "2026", "2026-03", "2025-01-01..2025-06-30", "all time"
    filters: list[FilterSpec] = []
    comparison: Optional[str] = None      # e.g. "vs 2025"
    entities: list[str] = []              # concrete things referenced by the last result: top product / best region...
    last_question: Optional[str] = None
    last_resolved_question: Optional[str] = None
    last_sql: Optional[str] = None
    last_summary: Optional[str] = None    # one-line deterministic summary of the last result
    last_top_entity: Optional[str] = None  # first-row label of the last categorical result (for "that region")
    assumptions: list[str] = []
    turn_count: int = 0
    # OPTIONAL (added for "the lowest region" follow-ups): dimension -> complete ranked entity list (best first) of the
    # most recent unlimited ranking of that dimension in this topic. Empty by default; old stored contexts stay valid.
    dimension_rankings: dict[str, list[str]] = {}


class ContextChip(BaseModel):
    kind: Literal["metric", "dimension", "period", "filter", "comparison", "entity"]
    label: str
    value: str


# ----------------------------------------------------------------------------- LLM plan
class SQLPlan(BaseModel):
    """Structured output the planner (LLM or rule-based demo planner) must return."""
    status: Literal["sql", "clarify", "unsupported"] = "sql"
    resolved_question: str = ""           # the question rewritten to be self-contained (follow-ups resolved)
    intent: str = ""                      # ranking | trend | comparison | kpi | breakdown | distribution | detail | other
    metrics: list[str] = []
    dimensions: list[str] = []
    filters: list[FilterSpec] = []
    time_period: Optional[str] = None
    comparison: Optional[str] = None
    assumptions: list[str] = []
    sql: Optional[str] = None
    clarification_question: Optional[str] = None
    unsupported_reason: Optional[str] = None
    query_explanation: str = ""           # plain-English description of what the SQL does (must not contain result numbers)
    chart_hint: Literal["auto", "kpi", "line", "bar", "scatter", "donut", "table"] = "auto"
    is_new_topic: bool = False            # true when the question does not build on the previous context


# ----------------------------------------------------------------------------- results / charts
class ColumnMeta(BaseModel):
    name: str
    label: str                                         # human readable
    type: Literal["number", "text", "date", "percent", "currency"]
    unit: Optional[str] = None                         # "INR", "%", "units", "count"


class ResultTable(BaseModel):
    columns: list[ColumnMeta]
    rows: list[list[Any]]
    row_count: int
    truncated: bool
    row_limit: int


class ChartSpec(BaseModel):
    type: Literal["kpi", "line", "bar", "hbar", "multi_line", "scatter", "donut", "table", "empty"]
    title: str
    x: Optional[str] = None
    y: list[str] = []
    series: Optional[str] = None
    x_label: Optional[str] = None
    y_label: Optional[str] = None
    y_format: Literal["currency", "percent", "number", "integer"] = "number"
    data: list[dict[str, Any]] = []       # taken verbatim from SQL result rows - never generated separately
    reason: str = ""                      # why this chart type was selected (shown to the user)
    warnings: list[str] = []              # e.g. "Showing first 500 rows"


# ----------------------------------------------------------------------------- explanation
class Fact(BaseModel):
    label: str
    value: Optional[float] = None
    formatted: str
    kind: Literal["total", "max", "min", "share", "change", "count", "average", "value"] = "value"


class Verification(BaseModel):
    name: str
    passed: bool
    detail: str


class Explanation(BaseModel):
    answer: str                            # headline sentence(s); numbers come from facts
    facts: list[Fact] = []                 # deterministic facts derived from the result
    interpretation: list[str] = []         # natural-language interpretation, no causal claims
    assumptions: list[str] = []
    caveats: list[str] = []
    query_explanation: str = ""
    verifications: list[Verification] = []  # only checks that actually ran
    narrative_source: Literal["deterministic", "llm_verified"] = "deterministic"


class MetricRef(BaseModel):
    id: str
    name: str
    definition: str
    unit: str


class TraceStep(BaseModel):
    stage: str
    status: Literal["ok", "skipped", "failed"]
    detail: str = ""
    duration_ms: float = 0.0


class ExecutionMeta(BaseModel):
    request_id: str
    duration_ms: float = 0.0               # SQL execution time
    total_ms: float = 0.0                  # whole pipeline
    row_count: int = 0
    truncated: bool = False
    row_limit: int = 500
    timeout_s: float = 3.0
    execution_mode: ExecutionMode = "demo_rules"
    provider: Optional[str] = None
    model: Optional[str] = None
    llm_calls: int = 0
    attempts: int = 0                      # SQL generation attempts (1 + corrections)
    validation: Literal["passed", "blocked", "not_run"] = "not_run"
    # set ONLY when the live LLM failed and the rule-based demo planner answered instead (never silent)
    fallback_note: Optional[str] = None


class AskResponse(BaseModel):
    request_id: str
    session_id: str
    outcome: Outcome
    message: str = ""                      # user-facing text for non-success outcomes
    question: str
    resolved_question: str = ""
    sql: Optional[str] = None
    table: Optional[ResultTable] = None
    chart: Optional[ChartSpec] = None
    explanation: Optional[Explanation] = None
    context: ConversationContext
    context_chips: list[ContextChip] = []
    metrics_used: list[MetricRef] = []
    meta: ExecutionMeta
    suggestions: list[str] = []
    refusal_category: Optional[str] = None
    clarification_question: Optional[str] = None
    trace: list[TraceStep] = []


# ----------------------------------------------------------------------------- audit / saved / schedules
class AuditRecord(BaseModel):
    request_id: str
    timestamp: str                         # ISO 8601 UTC
    session_id: str
    question: str
    resolved_question: Optional[str] = None
    intent: Optional[str] = None
    sql: Optional[str] = None
    validation_outcome: Literal["passed", "blocked", "not_run"] = "not_run"
    refusal_category: Optional[str] = None
    outcome: Outcome
    execution_status: Optional[str] = None  # ok | timeout | error | blocked | not_run
    duration_ms: Optional[float] = None
    row_count: Optional[int] = None
    truncated: Optional[bool] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    error_category: Optional[str] = None
    execution_mode: ExecutionMode = "demo_rules"


class SavedQuestion(BaseModel):
    id: int
    session_id: str
    question: str
    title: str
    folder: str = "General"
    created_at: str
    last_run_at: Optional[str] = None


class SavedQuestionCreate(BaseModel):
    question: str = Field(min_length=1, max_length=500)
    title: Optional[str] = Field(default=None, max_length=120)
    folder: str = Field(default="General", max_length=60)


class Schedule(BaseModel):
    id: int
    session_id: str
    saved_question_id: int
    frequency: Literal["daily", "weekly", "monthly"]
    created_at: str
    last_run_at: Optional[str] = None
    simulated: bool = True                 # always true: no emails are ever sent


class ScheduleCreate(BaseModel):
    saved_question_id: int
    frequency: Literal["daily", "weekly", "monthly"] = "weekly"


class Digest(BaseModel):
    id: int
    schedule_id: int
    session_id: str
    saved_question_id: int
    generated_at: str
    outcome: Outcome
    headline: str
    row_count: int = 0
    simulated: bool = True


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    db_connected: bool
    execution_mode: ExecutionMode
    llm_configured: bool
    provider: Optional[str] = None
    model: Optional[str] = None
    dataset_version: str
    metric_dictionary_version: str
    max_rows: int
    timeout_s: float
