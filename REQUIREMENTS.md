# REQUIREMENTS traceability - A26 "Text-to-SQL Data Analyst Agent with Charts" (AI/ML & Automation)

This file maps the assignment text (as supplied by the candidate) to the code. Status labels: **Implemented + tested**; **Implemented, rule-based mode only measured** (works, but accuracy was only measured with the rule-based demo planner, not an LLM); **Blocked: needs credential** (cannot be completed without an LLM API key or an account); **Not done**.

Verified 2026-12-15: backend `pytest -q` 703 passed; `pytest ../evaluation/tests -q` 53 passed; frontend `npm test` 72 passed (13 files), `npm run typecheck` clean, `npm run build` ok, `npm audit --omit=dev` 0 vulnerabilities. Benchmark numbers are read from `evaluation/results/latest.json` (mode `demo_rules`; the file was not regenerated while writing this document).

## Problem statement (A26)

Business teams wait days for analysts. Build an analyst agent that turns plain-English questions into safe read-only SQL, explains the answer, charts the result, and keeps an audit log - refusing anything that could modify data.

| Part of the problem | Where it is addressed | Status |
|---|---|---|
| Plain-English question -> safe read-only SQL | `backend/app/agent/pipeline.py`, planners in `backend/app/providers/` | See R1 |
| Explains the answer | `backend/app/agent/explain.py`, `AnswerCard.tsx`, `EvidencePanel.tsx` | See R4 |
| Charts the result | `backend/app/visualization/charts.py`, `ChartRenderer.tsx` | See R3 |
| Keeps an audit log | `backend/app/audit/store.py`, `AuditPage.tsx` | See R6 |
| Refuses anything that could modify data | `agent/guard.py`, `security/validator.py`, `execution/executor.py` | See R2 |

## Requirements (72 hours)

| # | Requirement (A26 text) | Implemented in | Verification method | Status | Remaining limitation |
|---|---|---|---|---|---|
| R1 | Schema-aware natural-language-to-SQL over a sample database | Live LLM: `providers/openai_compat.py` + prompts in `providers/base.py` (schema, approved relations, metric definitions, context, restrictions). No-key path: `providers/demo.py` (rule-based planner). Schema from `schema/introspect.py`, `data/schema.sql`, `data/business_dictionary.json`. UI: `AskPage.tsx`, `POST /api/ask` | `backend/tests/test_demo_planner.py`, `test_semantic_reliability.py`, `test_api_pipeline.py`; **`test_live_path.py`**: real local HTTP fake server speaking the OpenAI wire format (request shape, prompt contents without benchmark material, hostile SQL blocked, malformed output, 429 fallback). Benchmark in demo mode: 40/41 tuned, 27/39 unseen | **Implemented, rule-based mode only measured.** Live LLM: **Blocked: needs credential** | Live LLM has never run against a real model; no live accuracy. Rule planner refuses unfamiliar synonyms (paraphrase holdout 5/16); unseen holdout 69.2% |
| R2 | Read-only guardrails: block writes/DDL | Request guard `agent/guard.py`; SQLGlot AST validator `security/validator.py`; DB-level `?mode=ro` + `query_only` + authorizer in `execution/executor.py` | `test_validator.py`, `test_security_direct.py` (45+ attacks incl. DB layer without the validator), `test_api_pipeline.py`; benchmark security: must-block 58/58, `retail.db` SHA-256 unchanged | Implemented + tested | SQLGlot is not SQLite's parser (hence the DB-level layers); no external pen test; prompt-injection heuristics are bypassable (not the boundary) |
| R2a | Row limits | `executor.py` (outer `LIMIT max_rows+1`, 500 default, truncation disclosed) | `test_executor.py`, `test_api_pipeline.py::test_truncation_disclosed` | Implemented + tested | - |
| R2b | Timeout | `executor.py` progress-handler deadline (3 s default) | `test_executor.py`, `test_api_pipeline.py::test_timeout_outcome` | Implemented + tested | Bounded, not prevented: recursive CTEs and cross joins are allowed up to the timeout/row cap |
| R2c | (Supporting) request limits | ASGI body cap on received bytes (`main.py`), rate limit + concurrency cap (`api/routes.py`) | Body cap on received (chunked) bytes and bad `Content-Length`: `test_body_cap_enforced_on_actual_bytes_even_when_chunked`; invalid audit status 422: `test_invalid_audit_status_is_422_not_500`. Rate limiter (429) and concurrency cap (503): **no automated test**, checked by hand earlier | Implemented; body cap tested, rate/concurrency limits manually verified only | Rate limiter is in-memory per process; per session and per IP |
| R3 | Result table + auto chart | `visualization/charts.py` (rules from result shape), `ResultTable.tsx`, `ChartRenderer.tsx`, `lib/chartUtils.ts` | `test_charts.py`, `ResultTable.test.tsx`, `ChartRenderer.test.tsx`; chart validity 100% in the benchmark; browser smoke test shows chart + table at 4 widths | Implemented + tested | Chart choice is rule-based (KPI, line, multi-line, bar, hbar, donut, scatter, table); no user chart editing |
| R4 | Plain-English explanation of what the query did | `agent/explain.py` (`query_explanation`, facts, assumptions, caveats), "Interpreted as" line, "Checks performed" list, `AnswerCard.tsx`, `EvidencePanel.tsx` | `test_api_pipeline.py`, `test_semantic_reliability.py`; grounding (arithmetic-consistency) pass 100% in the benchmark | Implemented + tested (deterministic explanation); optional LLM sentence (`EXPLAIN_WITH_LLM`) **Blocked: needs credential** | Checks verify arithmetic consistency with the result rows, **not** that the SQL answered the question; no causal explanations by design; answer text for "largest drop" questions is awkward |
| R5 | Follow-up questions with context | `context/manager.py` (structured context: metric, dimensions, filters, period, last top entity, dimension rankings), demo-planner follow-up rules, `ContextChips.tsx`, `POST /api/context/reset` | `test_context.py`, `test_api_pipeline.py`, `ContextChips.test.tsx`; benchmark follow-up 7/7 (tuned); unseen holdout includes 7 follow-up turns | Implemented + tested; **rule-based mode only measured** | Follow-up inheritance can still surprise; LLM follow-ups never run |
| R6 | Query audit log | `audit/store.py` (SQLite `app.db`), `GET /api/audit` (invalid status -> 422), `AuditPage.tsx` | `test_store.py`, `test_api_pipeline.py::test_write_request_refused_recorded_and_db_unchanged`; session isolation test; browser smoke test checks the audit lists the requests | Implemented + tested | Not tamper-evident; ephemeral on free hosting; session ids are client-chosen |
| R7 | Accuracy test set with expected results | `evaluation/`: `benchmark_questions.json` (41 turns), `holdout_paraphrases.json` (16), `holdout_v2.json` (39, unseen), `security_cases.json` (72 entries), `reference_queries*.sql`, `verify_references.py`, `verify_holdout_v2.py`, `compare.py`, `run_benchmark.py`; `EvaluationPage.tsx` | `pytest ../evaluation/tests` (53); references independently recomputed in pure Python (39 benchmark; 35 of 39 for v2) | **Implemented, rule-based mode only measured**; live run **Blocked: needs credential** | Benchmark was tuned against; holdout sets are small; no LLM number |

## Data (A26)

| Requirement | Where | Verification | Status | Limitation |
|---|---|---|---|---|
| Public sample DB or generated | `data/generate_dataset.py` -> `data/retail.db` (fictional "RetailIQ": 500 customers, 12 stores, 100 products, 2,000 orders, 4,972 order items, 2,077 payments, 199 returns); `data/dataset_summary.json` | Deterministic (seed 20260101), regeneration byte-identical earlier; `foreign_key_check` empty, `integrity_check` ok | Implemented + tested | Synthetic; one dataset |
| 30 test questions with expected answers | `evaluation/benchmark_questions.json`: 41 question turns (37 answerable + 1 clarification + 1 unsupported + sequences) with expected result tables from reference SQL; plus 16 + 39 holdout questions and 72 security entries | `verify_references.py`, `verify_holdout_v2.py` (re-run: 35 of 39 independently verified) | Implemented + tested | Expected values encode the dictionary's definitions (e.g. Q25 sign convention) |

## Bonus (A26)

| Bonus | Implemented in | Verification | Status | Limitation |
|---|---|---|---|---|
| Saved questions library | `routes.py` `/api/saved*`, `SavedPage.tsx`, `components/saved/*`; folders; re-run in a fresh context | `test_store.py`, `test_saved_questions_schedules_digests_isolated`; browser smoke test visits Saved | Implemented + tested | Session-scoped only |
| Scheduled report digests (simulated) | `/api/schedules*`, `/api/digests`, `SchedulesPanel.tsx` | same tests | Implemented + tested, **simulated**: generated on demand, nothing runs on a timer, no email sent | Not a real scheduler |
| CSV export | `frontend/src/lib/csv.ts` (client-side, from the returned table; truncation disclosed) | `csv.test.ts` | Implemented + tested | Exports only returned rows (max 500) |

Extras beyond the brief: Schema Explorer, Evaluation Lab, business metric dictionary, labelled fallback to the demo planner when the live LLM is unavailable, frontend mock mode, responsive layout (screenshots at 1440/1280/768/390), Playwright smoke test (`scripts/e2e_smoke.py`).

## Suggested stack (A26): Python, SQLite/Postgres, LLM API free tier, charting library, web UI

Python 3.12 + FastAPI, SQLite, React + Recharts, one OpenAI-compatible LLM adapter intended for a free-tier Gemini/Groq key (**no key obtained; never run**; see `docs/LIVE_LLM_SETUP.md`). References (Altertable, Hex, Julius, ThoughtSpot) were looked at only at homepage level (`docs/PRODUCT_RESEARCH.md`); the build is original.

## Deliverables (A26)

| Deliverable | Location | Status |
|---|---|---|
| GitHub repo (must open without access requests) | https://github.com/Prithviraj2421/QueryLens-AI - commit `972f48c` pushed once earlier; this sprint's work is uncommitted/unpushed; repo visibility not verified here | **Not done** until the candidate commits, pushes and confirms the link opens logged-out |
| Live demo link | none | **Not done** (not deployed; manual: Render, see README). LLM mode on it is **Blocked: needs credential** |
| 3-minute demo video | none; script in `docs/DEMO_SCRIPT.md` (outputs re-verified) | **Not done** (manual) |
| README: setup | `README.md` | Done |
| README: assumptions | `README.md` | Done |
| README: trade-offs | `README.md`, `docs/TRADE_OFFS.md` | Done |
| README: pricing idea | `README.md` (unvalidated hypothesis) | Done |
| README: AI-tools disclosure | `README.md`, `docs/AI_DEVELOPMENT_LOG.md` | Done |

Other files: `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/EVALUATION.md`, `docs/LIVE_LLM_SETUP.md`, `docs/INTERVIEW_GUIDE.md`, `FINAL_RELEASE_REPORT.md`, `Dockerfile` + `render.yaml` (never built / never deployed).
