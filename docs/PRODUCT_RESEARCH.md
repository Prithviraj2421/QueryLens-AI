# Product research: conversational analytics references

Research date: 2026-12-15. Method: each product's public homepage and the relevant vendor/standards docs were fetched with a web-fetch tool, and the content was summarised by that tool; everything below is paraphrased. Only homepage-level marketing pages were read (no product trials, no deep docs), so "not described" means "not described on the page we read", not "absent from the product".

## Products

### Altertable - https://altertable.ai/ (fetched 2026-12-15)
- **What it is:** an "agentic data platform": connect data sources, then people, apps and agents ask plain-language questions (from Slack, chat assistants, coding tools or custom apps via MCP).
- **Workflow/UX:** the agent runs queries across sources and answers with a short summary plus charts (funnels, bars, timelines); it proposes next steps. No dedicated follow-up feature is described beyond these suggestions.
- **SQL transparency:** the page shows how many queries backed an answer and lets users run SQL directly.
- **Semantic layer:** metrics (e.g. what an "active customer" is) are defined once and reused by every agent; a knowledge graph ties data, code and metrics together.
- **Governance:** one role per person/app/agent controlling catalog read/write; agents act on behalf of the authorising user and can be read-only; SOC 2 is mentioned. Audit logging: not described on the page.

### Hex - https://hex.tech/ (fetched 2026-12-15)
- **What it is:** an AI analytics workspace mixing conversational self-serve analysis (threads in the app, Slack, MCP) with notebooks (SQL, Python, no-code) for deeper work.
- **Workflow/UX:** an agent builds charts and dashboards; practitioners can take over the same analysis in a notebook when a question outgrows chat.
- **Semantic layer:** a "context engine" (Context Studio) combines semantic models, table descriptions and business rules; data teams can inspect and refine it.
- **Trust:** built-in evals test context changes before production and measure the effect on agent accuracy; teams can review what people ask and whether answers were right.
- **Governance/audit:** enterprise permissions, usage visibility, export of projects to Git hosting as an audit trail, token-spend observability per project. Showing generated SQL to end users, follow-up handling and certification/endorsement: not described on the page.

### Julius AI - https://julius.ai/ and https://julius.ai/pricing
- **Could not be fetched.** Both URLs returned HTTP 403 Forbidden to our fetch tool on 2026-12-15. No Julius features are claimed in this document; it is excluded from the synthesis below.

### ThoughtSpot - https://thoughtspot.com/ (fetched 2026-12-15)
- **What it is:** an agentic analytics platform built on a governed semantic layer; "Spotter" is its AI analyst.
- **Workflow/UX:** plain-language questions answered against verified business definitions; drill-down, follow-up questions and "what changed" exploration; Spotter can read the charts, tabs and filters of an existing Liveboard so answers match what is on screen; proactive anomaly/driver/trend flagging; embeddable in other apps.
- **Semantic layer:** joins, calendars, calculations and security rules are defined centrally before questions are asked.
- **Governance:** governed definitions, built-in security, AI cost controls. SQL visibility and audit logging: not described on the page.

## Technical references read
| Topic | Source (fetched 2026-12-15) | Takeaway used in the design |
|---|---|---|
| SQLite authorizer | https://www.sqlite.org/c3ref/set_authorizer.html | One callback per connection, invoked at *prepare* time. Allow `SQLITE_SELECT`/`SQLITE_READ`, deny everything else; the page recommends this for untrusted SQL and also suggests limits (`sqlite3_limit`, `max_page_count`). Must stay installed during step (re-prepare). |
| SQLite progress handler | https://www.sqlite.org/c3ref/progress_handler.html | Callback every N VM instructions; non-zero return interrupts the query - basis for a real wall-clock timeout. Callback must not touch the connection. |
| Read-only URI | https://www.sqlite.org/uri.html | `file:...?mode=ro` opened with URI enabled gives a read-only connection; `immutable=1` skips locking but is unsafe if the file changes. `mode` is not inherited by `ATTACH`, so ATTACH must also be blocked. |
| SQLGlot | https://sqlglot.com/sqlglot.html | `parse`/`parse_one` build an AST (`ParseError` on syntax errors); multiple statements come back as several trees/a Block; `find_all(exp.Table)` enumerates relations. The parser is lenient, so successful parse is not proof the SQL is valid or safe - validate the AST *and* enforce at the DB layer. |
| JSON output | Gemini compat page, Groq structured-outputs page, OpenRouter structured-outputs page (URLs in PROVIDERS.md) | `response_format` with `json_schema` is widely supported but per-model/per-endpoint; `json_object` only guarantees syntactically valid JSON. The app must still validate the plan with Pydantic and retry/fallback on failure. |

## Synthesis of patterns
| Pattern | Altertable | Hex | ThoughtSpot | QueryLens |
|---|---|---|---|---|
| Plain-language questions in chat | yes | yes | yes | yes |
| Central metric definitions / semantic layer | yes | yes | yes | yes, plus shown to users |
| Query/SQL visibility | query count, direct SQL | not described | not described | full SQL + pipeline trace on every answer |
| Charts with the answer | yes | yes | yes | yes (chart spec from result shape) |
| Follow-up questions | suggestions | threads | yes | session context + suggested follow-ups |
| Role/permission governance | yes | yes | yes | read-only gateway; single dataset (no multi-tenant roles) |
| Accuracy evals | not described | yes (evals) | not described | benchmark in repo, results shown in UI |
| Audit trail | not described | Git export, usage observability | not described | per-request audit log |

## Original design decisions for QueryLens
**Adopted as ideas**
- A single governed definition of each business metric (revenue, profit, return rate) that the LLM must use instead of inventing formulas - the idea shared by all three products. Implemented as SQL views plus `business_dictionary.json`.
- Eval-driven accuracy (Hex's idea): changes to prompts or the dictionary are judged by a benchmark run, not by impression.
- Conversational follow-ups that reuse the previous result context.

**Deliberately different**
- **Semantic dictionary exposed to users:** the metric definitions are browsable in the UI, not hidden in an admin tool, so a reader can check what "revenue" means.
- **Verified-only badges:** a "verified" badge is shown only when the pipeline actually passed AST validation, read-only execution and numeric verification of the explanation against the result rows; otherwise the answer is labelled unverified or refused.
- **Transparent SQL + trace:** the exact SQL, the validation outcome, timings and row counts are shown for every answer.
- **Audit log:** every question, generated SQL, verdict and outcome (including blocked attempts) is written to a separate writable database the executor cannot reach.
- **Benchmark-driven accuracy:** published pass rates come from a runnable benchmark with stored results; no numbers are hand-written.
- **Honest demo mode:** without an LLM key the app uses a deterministic rule-based planner over the dictionary, runs the same safety gateway on real data, and labels itself as demo mode - it is never presented as an LLM.
- Out of scope versus the products above: multi-source connectors, role-based catalogs, SOC 2-style compliance, proactive anomaly detection, embedding.
