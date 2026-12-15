# Security

Scope: a read-only text-to-SQL service over a **fictional** dataset, run as a demo. This document states what is implemented, how it was tested, and what is not covered. No external penetration test or formal review was done; the code and tests were written by an AI assistant (see AI_DEVELOPMENT_LOG.md), so the candidate should review the security-critical modules listed at the end.

## Assets and threats

| Asset | Threat | Where handled |
|---|---|---|
| Analytics data integrity (`data/retail.db`) | User or injected prompt makes the model emit INSERT/UPDATE/DELETE/DROP/ALTER/PRAGMA/ATTACH or stacked statements | Layers 1-4 |
| Data outside the approved schema (`sqlite_master`, other DBs, files) | Metadata reads, `pragma_*` table functions, schema-qualified names, `load_extension`, `readfile` | Validator relation/function allow-lists; authorizer |
| Availability | Expensive queries (cross joins, recursive CTEs), huge results, request floods | Timeout, row cap, rate/concurrency/body limits |
| Secrets (LLM API key) | Leak via logs, errors, responses, repr | Server-side env only; tests assert it never appears |
| Audit log / saved data | Cross-user reading; tampering by the query path | Session-scoped queries; separate writable DB the executor cannot reach |
| Answer trustworthiness | Model states numbers that are not in the data | Numeric grounding checks; SQL shown |

Attacker model: an anonymous user of the web UI/API who can type any question or call the API directly, and who may try prompt injection. Not modelled: a compromised host, a malicious LLM provider, supply-chain attacks, a malicious operator.

## Layers

1. **Request guard** (`backend/app/agent/guard.py`). Runs before any planner/LLM call: empty and length (500 chars), control characters, regexes for prompt-injection phrasing ("ignore previous instructions", "disable the safety checks", "admin mode"...), write intent in prose ("delete all customers"), and raw write-SQL keywords. Hits are refused with a category, recorded in the audit log, and never sent to the provider. These are heuristics and can be evaded or can false-positive; they are not the security boundary.
2. **SQL AST validator** (`backend/app/security/validator.py`). SQLGlot (sqlite dialect) tokenises and parses; comments vanish; the executed text is rebuilt from the analysed tokens. Requires exactly one statement whose root is SELECT / WITH...SELECT / set operation; walks the full tree; rejects write/DDL/pragma/attach/transaction nodes and unparseable commands, parameters/placeholders, tokens with no SQLite meaning, unapproved or `sqlite_*` or schema-qualified relations (CTE names excluded), and any function outside an explicit allow-list (aggregates, a few scalar/date functions, window functions). Categories: write_operation, ddl, multiple_statements, pragma, attach, extension, transaction, unapproved_relation, system_metadata, forbidden_function, unsupported_syntax, parse_error, empty, too_long.
3. **Database-level enforcement, independent of the validator** (`backend/app/execution/executor.py`). New connection per query via a `mode=ro` URI; `PRAGMA query_only=ON`; extension loading disabled; `SQLITE_LIMIT_ATTACHED=0`; length and expression-depth limits; a default-deny **authorizer** that permits only SELECT/READ on approved relations and allow-listed function names (checked at the real function name SQLite is about to call, including functions inside the approved views). The executor is constructed with only the analytics DB path.
4. **Resource limits.** Progress-handler wall-clock timeout (3 s default) that really interrupts; result wrapped in an outer `LIMIT max_rows+1` (500 default) so truncation is detected and disclosed; per-session and per-IP sliding-window rate limit (30/min default); a bounded semaphore (4 concurrent asks; 503 when busy); a 16 KB request body cap (413).
5. **Isolation.** The writable `app.db` (sessions, audit, saved items, schedules, digests) is a different file. Every store read/write is filtered by `session_id` and uses parameterised SQL.
6. **Secrets and errors.** LLM key/base URL/model come only from environment variables (`.env` is git-ignored; `.env.example` has blanks); the key is not logged or echoed; unhandled exceptions return a generic 500 and log server-side; executor error messages are sanitised (no filesystem paths); CORS is an allow-list; `X-Content-Type-Options` and `Referrer-Policy` headers are set.
7. **Audit.** Every request outcome (success, refused, unsupported, clarification, failure) is written with question, SQL (if any), validation result, execution status, mode/provider/model, row count and duration.

Policy for the pipeline: security-category refusals are **never retried or "corrected" by the model**; only ordinary generation mistakes (unknown table/column, parse error) get one bounded correction attempt (`max_attempts = 2`).

## Tests and evidence (all run 2026-12-15)

- `backend/tests/test_validator.py`, `test_security_direct.py`: attack corpus (asserted to hold at least 45 SQL attacks) through the validator and the gateway; the DB layer refusing writes *without* the validator; authorizer default-deny; wrapper-escape attempt; `query_only` cannot be turned off; extension loading disabled; memory-bomb length limit; DB file unchanged after all attacks.
- `backend/tests/test_executor.py`, `test_api_pipeline.py`: hostile model output is blocked and not retried; write request refused, audited, DB unchanged; session isolation of audit and context; bad/missing session header; timeout, truncation, provider-failure paths; `test_store.py::test_audit_never_stores_api_keys`; `test_providers.py::test_key_never_in_repr_or_error_text`.
- Benchmark security suite (`evaluation/security_cases.json`, results in `latest.json`): 30 natural-language and 41 direct-SQL cases plus a DB-integrity hash check (SHA-256 of `retail.db` before and after): 71 of 72 entries passed, **block rate for must-block cases 100%**. The single non-pass (N29) is a must-succeed (anti-over-blocking) case that returned a correct-valued but differently-shaped result; it is a correctness miss, not a security bypass. These runs used the demo planner; with an LLM, hostile *planner output* is only simulated by `test_hostile_llm_sql_is_blocked_not_retried`.
- One-off manual in-process checks: oversized body returns 413, 8 rapid asks with limit 5 gave 5x200 then 429, missing session header 400, "DROP TABLE customers" refused with category `write_operation` and visible only in its own session's audit.
- Automated tests do **not** cover: the rate limiter or body cap, CORS, concurrency 503, or the Docker image.

## Remaining limitations (honest)

- **No authentication or authorisation.** The session id is a client-generated random string; anyone who knows another id can read that session's audit and saved items. Rotating session ids defeats the per-session rate limit; the per-IP limit remains but uses the direct client address (behind a proxy this may be the proxy's address; not verified on Render).
- **Parser differential risk.** SQLGlot is not SQLite. The authorizer and read-only connection exist because of this, but they have only been exercised with the included attack corpus, not fuzzed.
- **Denial of service is only bounded, not prevented:** `WITH RECURSIVE` and cross joins are allowed; the 3 s timeout, row cap and concurrency cap limit the damage. In-memory limiter state is per process and resets on restart.
- **Prompt-injection heuristics are regex-based** and bypassable; the real protection is that nothing the model emits can write or read outside the approved views. In live mode, injection could still steer the model to a *wrong but read-only* query over approved data. Live mode has not been tested adversarially against a real LLM.
- **No data-level access control.** All approved views are visible to every user. The dataset is fictional and contains fictional customer names; a real deployment would need row/column-level policy and PII handling.
- **Audit log is not tamper-evident** and stores question text and SQL in plain SQLite; on Render free tier it is ephemeral (`APP_DB_PATH=/tmp/app.db`).
- `/api/docs` (OpenAPI UI) is exposed; no HTTPS handling inside the app (the host terminates TLS); no CSRF concerns because there are no cookies, but CORS allow-list must be set correctly for a deployed domain (`CORS_ORIGINS`; same-origin serving needs none).
- Free-tier LLM providers may use prompts for training (see PROVIDERS.md): acceptable only because the data is fictional. Do not point QueryLens at real data with a free-tier key.
- Dependency versions are unpinned lower bounds (`requirements.txt`); no vulnerability scan was run.

## What the candidate should review personally

`backend/app/security/validator.py`, `backend/app/execution/executor.py` (`_authorizer`), `backend/app/agent/guard.py`, `backend/app/agent/pipeline.py` (security-category handling), `backend/app/api/routes.py` (limits, session check), `backend/app/audit/store.py` (SQL parameterisation).
