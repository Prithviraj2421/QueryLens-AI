# QueryLens AI — Architecture & Module Contracts

> *The LLM interprets the question. The database computes the facts. The application verifies and presents the evidence.*

One repo, one deployable: a FastAPI service that also serves the built React app (`frontend/dist`).

```
Browser (React/TS/Vite/Tailwind/Recharts)
   │  fetch /api/*   (header X-Session-Id: random UUID kept in localStorage)
   ▼
FastAPI  app/main.py (ASGI body cap on received bytes) ── app/api/routes.py (rate limit, concurrency cap, safe errors)
   │
   ▼  AnalystAgent.ask()   app/agent/pipeline.py
 1 validate request ─ 2 load session context ─ 3 planner (LLM adapter OR demo rules; labelled fallback to demo rules on LLM quota/unavailable/timeout) with schema+metric context
 4 SQL plan (pydantic) ─ 5 security gateway: SQLGlot AST validator ─ 6 read-only executor (ro URI, authorizer, timeout, row cap)
 7 result inspection ─ 8 facts + chart spec ─ 9 grounded explanation (+ numeric verification) ─ 10 context update ─ 11 audit write
   │                                      │
   ▼                                      ▼
 data/retail.db  (immutable, opened mode=ro)      runtime/app.db (writable: sessions, audit, saved, schedules)
```

## Key decisions (see TRADE_OFFS.md for more)
* **SQLite** for the analytical dataset (zero-ops, free hosting, file-based, supports `mode=ro`, authorizer and progress handler = real read-only + real timeout).
* **Two databases.** The executor can only open `retail.db`; the writable `app.db` is a different file the executor has no path to.
* **Money = integer paise** in base tables; approved views expose INR. Business logic (revenue, profit, returns) lives in **views** (`v_sales_lines`, `v_orders`) so it is defined once.
* **One OpenAI-compatible provider adapter** (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL` from env). Works with Gemini's OpenAI-compat endpoint, Groq, OpenRouter, etc. No model name is hardcoded.
* **Labelled modes.** `demo_rules` = deterministic rule-based planner over the semantic dictionary: same safety gateway, real results, never presented as an LLM. `live_llm` = the OpenAI-compatible adapter (implemented, never run against a real model). The mode is returned in `/api/health` and every answer's `meta.execution_mode`, shown as a badge in the UI, and written to every audit record.
* **Fallback.** With `FALLBACK_TO_DEMO=true` (default) a `live_llm` request that fails with quota/unavailable/timeout is re-planned by the demo planner, still passing the validator and executor, and flagged: `meta.fallback_note` is set, the UI shows a notice, audit mode is `demo_rules` with error category `provider_<kind>_fallback`. Bad key and malformed model output are reported as `provider_failure`, not fallbacks. The benchmark runner excludes fallback answers from live accuracy.
* **Body cap.** `BodyLimitMiddleware` (pure ASGI, `main.py`) rejects bodies over 16 KB with 413 by counting bytes actually received (chunked bodies included); a malformed `Content-Length` gets 400.
* **No multi-agent framework, no vector DB**: the schema fits in ~2k tokens; the pipeline is a plain, testable function chain.

## Module contracts (Python 3.12, `backend/app/`)

### `security/validator.py`
```python
@dataclass(frozen=True)
class ValidationResult:
    ok: bool
    category: str | None      # see categories below; None when ok
    reason: str               # safe, user-presentable
    sql: str | None           # normalised single statement when ok
    relations: tuple[str, ...]  # tables/views referenced (lowercase)
CATEGORIES = write_operation | ddl | multiple_statements | pragma | attach | extension | transaction |
             unapproved_relation | system_metadata | forbidden_function | unsupported_syntax | parse_error | empty | too_long
def validate_sql(sql: str, allowed_relations: set[str], max_chars: int = 6000) -> ValidationResult
```
SQLGlot AST (dialect `sqlite`): exactly one statement; root must be `SELECT`/`WITH…SELECT`/`UNION|INTERSECT|EXCEPT` of selects; walk the whole tree (subqueries, CTEs) — any DML/DDL/Pragma/Command/Attach node, unknown relation (CTE names excluded), `sqlite_*` relation, schema-qualified relation (`main.x`, `other.x`), or function outside the allow-list is rejected. Comments are stripped before analysis. Never regex-only.

### `execution/executor.py`
```python
@dataclass
class ExecutionResult:
    status: Literal["ok","timeout","error","blocked"]
    columns: list[str]; rows: list[list[Any]]; row_count: int; truncated: bool
    duration_ms: float; error_category: str | None; error_message: str | None  # message is safe/sanitised
class QueryExecutor:
    def __init__(self, db_path: Path, allowed_relations: set[str], max_rows: int = 500, timeout_s: float = 3.0): ...
    def execute(self, validated_sql: str) -> ExecutionResult      # raises nothing; always returns a result
class SafeQueryGateway:   # validate + execute, used by pipeline and benchmark
    def __init__(self, executor: QueryExecutor, max_sql_chars: int)
    def run(self, sql: str) -> tuple[ValidationResult, ExecutionResult | None]
```
Defence in depth: URI `<db path as file: URI>?mode=ro` (read-only; no `immutable` parameter) + `PRAGMA query_only=ON` + `enable_load_extension(False)` + `set_authorizer` (only SELECT/READ/FUNCTION on allowed relations; deny everything else, including ATTACH/PRAGMA/transactions) + `set_progress_handler` deadline (real interruption) + wrapped `SELECT * FROM (<sql>) LIMIT max_rows+1` to detect truncation + a fresh connection per query. The executor never receives the `app.db` path.

### `schema/introspect.py`
```python
class SchemaService:
    def __init__(self, db_path: Path, descriptions_path: Path, dictionary: "BusinessDictionary")
    def allowed_relations(self) -> set[str]                # base tables + approved views, lowercase; excludes sqlite_*
    def explorer(self) -> dict                              # JSON for GET /api/schema (see below)
    def preview(self, name: str, limit: int = 10) -> dict   # {"columns":[...],"rows":[[...]]}; raises KeyError if not allowed
    def prompt_context(self, question: str, context: ConversationContext | None) -> str   # compact schema text for the LLM
    def column_names(self) -> dict[str, list[str]]          # relation -> columns (for validator tests / demo planner)
```
`explorer()` returns `{"dataset_version", "date_range", "tables":[{name, kind:"table"|"view", description, grain, row_count, columns:[{name,type,description,pk,fk:{table,column}|null, sample_values:[...]|null}], }], "relationships":[{from_table,from_column,to_table,to_column}], "metrics":[...dictionary metrics...], "global_rules":{...}}`. Everything derived from `sqlite_master`/`PRAGMA table_info`/`foreign_key_list`/`COUNT(*)` — `sample_values` only for low-cardinality text columns (<=12 distinct).

### `semantics/dictionary.py`
```python
class BusinessDictionary:
    @classmethod
    def load(cls, path: Path) -> "BusinessDictionary"
    version: str; dataset_version: str
    def metrics(self) -> list[dict]; def get(self, metric_id: str) -> dict | None
    def match_metrics(self, text: str) -> list[str]          # ids whose name/synonyms appear in text (longest match first)
    def prompt_block(self, metric_ids: list[str] | None = None) -> str  # compact definitions + global rules + query patterns
    def refs(self, metric_ids: list[str]) -> list[MetricRef]
    def raw(self) -> dict
```

### `visualization/charts.py`
```python
def infer_columns(columns: list[str], rows: list[list], metric_units: dict[str,str] | None = None) -> list[ColumnMeta]
def build_chart(columns: list[ColumnMeta], rows: list[list], intent: str = "", chart_hint: str = "auto",
                truncated: bool = False, title: str = "") -> ChartSpec
```
Deterministic rules from the brief (single number → kpi; date/month + metric → line; multiple metrics over time → multi_line; categorical + metric → bar/hbar (hbar when >6 categories or long labels); two numeric → scatter only if hint says so or no categorical column; part-to-whole donut only when ≤6 categories, all values ≥0, and intent/hint is `distribution`/share; otherwise table; empty → `empty`). `data` is built **from the result rows only**. Dates sorted chronologically; nothing silently dropped (if capped, warning added).

### `audit/store.py` — `AppStore(app_db_path)` (sqlite, parameterised queries only)
`init()`, `write_audit(AuditRecord)`, `list_audit(session_id, status=None, q=None, limit=100) -> list[AuditRecord]`, `get_audit(session_id, request_id)`, `get_context(session_id) -> ConversationContext`, `save_context(session_id, ctx)`, `reset_context(session_id)`, saved questions (`add_saved`, `list_saved`, `delete_saved`, `update_saved_folder`, `get_saved`, `touch_saved`), schedules (`add_schedule`, `list_schedules`, `delete_schedule`, `get_schedule`, `touch_schedule`), digests (`add_digest`, `list_digests`). Every read is filtered by `session_id` → users never see each other's data.

### `providers/`
```python
class ProviderError(Exception): kind in {"missing_key","quota","unavailable","timeout","invalid_response"}
class PlannerProvider(Protocol):
    name: str; model: str | None; mode: ExecutionMode
    def plan(self, system: str, user: str) -> SQLPlan      # raises ProviderError
    def complete_text(self, system: str, user: str) -> str # optional narrative step; demo raises NotImplementedError
```
* `openai_compat.py` — `OpenAICompatProvider(base_url, api_key, model, timeout)`: POST `{base_url}/chat/completions` with JSON mode; strict parse into `SQLPlan` (malformed → `ProviderError("invalid_response")`); maps 401/403→missing_key, 429→quota, 5xx/connect→unavailable, timeout→timeout. The API key is never logged.
* `demo.py` — `DemoRulesPlanner(dictionary)`: deterministic planner. Parses metric (via synonyms), dimension, year/month/period, category/region/channel/segment filters, top-N, ranking, trend, comparison with previous year, and **follow-ups using the structured context** (inherits metric/dimensions/filters/period; "what about only electronics", "compare with previous year", "top 3 products in the best region" using `last_top_entity`). Emits only SQL over the approved views. Filter-only follow-ups ("Only online orders") keep the metric and grouping; "drop the filter" removes filters; "best region" back-references use `dimension_rankings` stored in the context; context is left unchanged after a failed turn. Wording it does not understand (an unknown noun that would change the meaning) → `status="unsupported"` or a clarification rather than a silent substitution; periods outside the data window are refused. It takes `(question, context)` through `plan_demo(question, context) -> SQLPlan`; `plan()` for the Protocol parses the same fields from the user prompt's `QUESTION:` and `CONTEXT_JSON:` sections.

### `agent/pipeline.py` — owned by the integrator
`AnalystAgent(settings, schema_service, dictionary, gateway, store, provider)`; `ask(session_id: str, req: AskRequest) -> AskResponse`.

## HTTP API (`/api`, all JSON). `X-Session-Id` header (8–64 chars `[A-Za-z0-9_-]`) scopes everything session-owned.
| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `Health` |
| GET | `/api/suggestions` | `{"questions":[str,…]}` starter questions that work in both modes |
| POST | `/api/ask` | body `AskRequest` → `AskResponse` (HTTP 200 even for refusals/errors; transport errors use 4xx/5xx `{"detail":…}`; 429 when rate-limited) |
| GET | `/api/context` | current `ConversationContext` + `chips` |
| POST | `/api/context/reset` | clears context → `{context, chips}` |
| GET | `/api/schema` | explorer JSON (above) |
| GET | `/api/schema/preview/{name}` | ≤10 rows |
| GET | `/api/metrics` | `{version, global_rules, metrics:[…], query_patterns:[…]}` |
| GET | `/api/audit?status=&q=&limit=` | `AuditRecord[]` for this session; invalid `status` -> 422 |
| GET | `/api/audit/{request_id}` | `AuditRecord` |
| GET | `/api/evaluation` | saved benchmark JSON (`evaluation/results/latest.json`) + `{"source":"saved_results"}`; 404-shaped `{"available":false}` if none |
| GET/POST | `/api/saved` | list / create (`SavedQuestionCreate`) |
| DELETE | `/api/saved/{id}` | |
| PATCH | `/api/saved/{id}` | `{folder?, title?}` |
| POST | `/api/saved/{id}/run` | re-runs in a fresh context → `AskResponse` |
| GET/POST | `/api/schedules` | simulated digest schedules (`ScheduleCreate`) |
| DELETE | `/api/schedules/{id}` | |
| POST | `/api/schedules/{id}/run` | generates a simulated digest now (no email is ever sent) → `Digest` |
| GET | `/api/digests` | `Digest[]` |

CSV export is client-side from `AskResponse.table` (all returned rows, truncation disclosed in the filename/header) plus the audit/benchmark views.

## Security layers (summary — details in SECURITY.md)
1 request validation & length caps, prompt-injection heuristics → 2 AST validation (SQLGlot) → 3 operation/function/relation allow-lists → 4 SQLite `mode=ro` + `query_only` + authorizer + no extensions + separate app DB → 5 row cap & progress-handler timeout & concurrency/rate limits → 6 server-side secrets, safe errors, CORS allow-list, per-session isolation → 7 full audit trail.
