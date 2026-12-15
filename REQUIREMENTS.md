# REQUIREMENTS traceability

**Important caveat on numbering.** The original assignment text was not available to the author of this file. Mandatory items M1-M11 below are a *provisional* grouping by feature area, and the bonus list is inferred from what the project contains. **The candidate must re-map these rows to the numbering in the real brief before submitting.** Nothing here claims a requirement the code does not implement.

Status labels: **Implemented + tested** (an automated test exercises it and was run), **Implemented** (code exists, verified manually or by a one-off check, no dedicated automated test), **Implemented, demo-mode only measured** (works, but accuracy was only measured with the rule-based planner), **Not done**.

Verification on 2026-12-15: backend `pytest` 626 passed; `pytest ../evaluation/tests` 21 passed; frontend `tsc --noEmit` clean, `vitest` 57 passed (10 files), `vite build` succeeded; demo benchmark re-run reproduced `latest.json` (35/41, holdout 9/16, security 71/72). In-process API checks (body cap 413, rate limit 429, missing session 400, refusal recorded in audit, session isolation) were run once by hand.

## Mandatory (provisional numbering)

| # | Requirement | Implemented in | Tests / evidence | Status |
|---|---|---|---|---|
| M1 | Natural-language question input in a web UI | `frontend/src/pages/AskPage.tsx`, `components/Composer.tsx`, `EmptyState.tsx`, `POST /api/ask` in `backend/app/api/routes.py` | `Composer.test.tsx`, `backend/tests/test_api_pipeline.py` (`test_success_has_table_chart_explanation_and_audit`, `test_question_length_validation`) | Implemented + tested |
| M2 | Convert the question to SQL with an LLM | `backend/app/providers/openai_compat.py`, `providers/base.py` (prompts, strict `SQLPlan` parsing), `agent/pipeline.py` | `backend/tests/test_providers.py` (12 tests with mocked HTTP) | Implemented; **never run against a real LLM (no key)**; mocked-HTTP tests only |
| M2a | Works without an LLM key (labelled fallback) | `providers/demo.py` (`DemoRulesPlanner`), `agent/factory.py`, `ModeBadge.tsx` | `backend/tests/test_demo_planner.py`; benchmark `latest.json` | Implemented, demo-mode only measured (rule-based planner, not an LLM) |
| M3 | Execute SQL safely against a database | `backend/app/execution/executor.py` (`QueryExecutor`, `SafeQueryGateway`), `data/retail.db` | `test_executor.py`, `test_security_direct.py` | Implemented + tested |
| M4 | SQL safety validation (block writes, injection, unsafe SQL) | `backend/app/security/validator.py` (SQLGlot AST), `agent/guard.py`, authorizer in executor | `test_validator.py`, `test_security_direct.py`, benchmark security cases (41 SQL + 30 NL; all must-block cases blocked) | Implemented + tested |
| M5 | Show results as a table and a suitable chart | `backend/app/visualization/charts.py`, `frontend/components/ResultTable.tsx`, `ChartRenderer.tsx`, `lib/chartUtils.ts` | `test_charts.py`, `ResultTable.test.tsx`, `ChartRenderer.test.tsx`; chart validity 100% in benchmark | Implemented + tested |
| M6 | Plain-language explanation of the result | `backend/app/agent/explain.py`, `components/AnswerCard.tsx`, `EvidencePanel.tsx` | Grounding pass rate 100% in benchmark (checks run on every answered turn); `test_api_pipeline.py` | Implemented + tested (deterministic explanation; optional LLM narrative is not exercised live) |
| M7 | Conversation context / follow-up questions | `backend/app/context/manager.py`, demo planner follow-up rules, `components/ContextChips.tsx` | `test_context.py` (11), `test_api_pipeline.py::test_followup_context_and_reset`; benchmark follow-up accuracy 57.1% (4/7) | Implemented + tested; follow-up accuracy is weak and demo-mode only measured |
| M8 | Schema awareness and business semantic layer / metric definitions | `data/schema.sql`, `data/business_dictionary.json`, `data/schema_descriptions.json`, `backend/app/schema/introspect.py`, `semantics/dictionary.py`, `pages/SchemaPage.tsx`, `components/schema/*` | `test_schema.py`, `test_semantics.py`, `test_api_pipeline.py::test_schema_metrics_preview_and_evaluation_endpoints` | Implemented + tested |
| M9 | Audit logging / query history | `backend/app/audit/store.py`, `pages/AuditPage.tsx`, `GET /api/audit` | `test_store.py` (12), `test_api_pipeline.py::test_write_request_refused_recorded_and_db_unchanged`; manual check that a refusal appears in a session's audit and not in another's | Implemented + tested |
| M10 | Evaluation / benchmark of accuracy | `evaluation/` (41 questions, reference SQL, `verify_references.py`, `compare.py`, `run_benchmark.py`, holdout, security cases), `pages/EvaluationPage.tsx`, `GET /api/evaluation` | `evaluation/tests/test_compare.py` (21); `EvaluationPage.test.tsx`; demo run reproduced | Implemented, demo-mode only measured: 35/41, holdout 9/16 (optimistic, see docs/EVALUATION.md). **No live-LLM result.** |
| M11 | Error handling and honest failure states (unsupported, clarification, timeout, provider errors, empty result) | `agent/pipeline.py` (outcomes), `PROVIDER_MESSAGES`, `components/OutcomeStates.tsx`, `services/errors.ts` | `test_api_pipeline.py` (`test_provider_failures_are_explicit`, `test_timeout_outcome`, `test_empty_result_is_not_zero`, `test_hallucinated_table_gets_one_correction_then_unsupported`, `test_truncation_disclosed`), `OutcomeStates.test.tsx` | Implemented + tested |

## Bonus / extra features

| Feature | Implemented in | Tests / evidence | Status |
|---|---|---|---|
| Conversation context chips + reset | `ContextChips.tsx`, `POST /api/context/reset` | `test_context.py`, `test_followup_context_and_reset` | Implemented + tested |
| CSV export | `frontend/src/lib/csv.ts` (client-side) | `csv.test.ts` | Implemented + tested |
| Saved questions with folders | `routes.py` `/api/saved*`, `pages/SavedPage.tsx`, `components/saved/*` | `test_store.py`, `test_saved_questions_schedules_digests_isolated` | Implemented + tested |
| Scheduled digests | `/api/schedules*`, `/api/digests`, `SchedulesPanel.tsx` | same tests | Implemented but **simulated**: generated on demand, nothing runs on a timer, no email is sent |
| Schema Explorer with relationship graph and previews | `SchemaPage.tsx`, `RelationshipGraph.tsx`, `/api/schema/preview/{name}` | `test_schema.py`; visual rendering not covered by an automated UI test | Implemented + tested (backend); UI Implemented |
| Evaluation Lab UI | `EvaluationPage.tsx` | `EvaluationPage.test.tsx` | Implemented + tested |
| Holdout paraphrase set (overfitting detector) | `evaluation/holdout_paraphrases.json` | Result 9/16 | Implemented, demo-mode only measured |
| Security test suite incl. over-blocking guards | `evaluation/security_cases.json`, `backend/tests/test_security_direct.py` | 71/72 benchmark security entries; 1 non-pass is a correctness case, not a bypass | Implemented + tested |
| Verified-answer numeric grounding | `explain.py` (`numeric_claims_grounded`, `recompute_checks`) | grounding pass 100% in benchmark | Implemented + tested |
| Rate limit, concurrency cap, body-size cap | `api/routes.py`, `main.py` | Checked once in-process (429, 413, 400); **no automated test** | Implemented (manually verified) |
| Responsive layout, accessibility labels | `Layout.tsx` (mobile bottom nav), aria labels | No automated visual/a11y test; no screenshot QA recorded in this log | Implemented (not systematically verified) |
| Frontend mock mode | `services/mock*.ts` | none dedicated (`api.test.ts` tests the real client) | Implemented, not tested |
| Windows scripts | `scripts/dev.ps1`, `scripts/test.ps1` | `test.ps1 -SkipFrontend` run successfully; `dev.ps1` parse-checked only | `test.ps1` verified; `dev.ps1` Implemented, not executed end-to-end |
| Live-LLM benchmark | `evaluation/run_benchmark.py --mode live` | Not run | **Not done** (needs an API key) |
| Real email delivery of digests | - | - | **Not done** |
| Authentication / user accounts / roles | - | - | **Not done** (session id only) |
| Multiple data sources / uploads | - | - | **Not done** |

## Deliverables

| Deliverable | Location | Status |
|---|---|---|
| Source code | `backend/`, `frontend/`, `data/`, `evaluation/` | Done; **not in git yet** |
| README | `README.md` | Done |
| Architecture doc | `docs/ARCHITECTURE.md` | Done |
| Security doc | `docs/SECURITY.md` | Done |
| Evaluation doc and results | `docs/EVALUATION.md`, `evaluation/results/latest.json` | Done (demo mode only) |
| Trade-offs | `docs/TRADE_OFFS.md` | Done |
| Demo script | `docs/DEMO_SCRIPT.md` | Done; questions verified in demo mode |
| AI development log / disclosure | `docs/AI_DEVELOPMENT_LOG.md` | Done |
| Product research / provider research | `docs/PRODUCT_RESEARCH.md`, `docs/PROVIDERS.md` | Done (research from web-fetch summaries, homepage-level) |
| Dataset + generator | `data/` (fictional, deterministic) | Done |
| Tests | `backend/tests`, `evaluation/tests`, `frontend/src/**/*.test.*` | 626 + 21 + 57 passing |
| Deployment config | `Dockerfile`, `render.yaml`, `.dockerignore`, `.env.example` | Written; **never built or deployed** |
| Public GitHub repository | - | **Not done** (manual) |
| Live deployed URL | - | **Not done** (manual) |
| Demo video | - | **Not done** (manual; script is ready) |
