# QueryLens AI

**Ask business questions in plain English; get a verified, explained, charted answer computed by SQL over a read-only database.**

> The LLM interprets the question. The database computes the facts. The application verifies and presents the evidence.

QueryLens AI is a text-to-SQL analyst agent (assignment A26, "Text-to-SQL Data Analyst Agent with Charts") over a **fictional** retail dataset ("RetailIQ", an Indian multi-channel retailer). Every answer shows the exact SQL, the business-metric definitions used, a result table, a chart chosen from the result's shape, an explanation whose numbers are checked against the result rows, and an audit record.

| | |
|---|---|
| Demo video | Not recorded yet |
| Live demo URL | **None - not deployed** |
| Repository | https://github.com/Prithviraj2421/QueryLens-AI (an earlier version, commit `972f48c`, was pushed once; later work is local until committed and pushed) |

![Answer with chart, table and evidence](docs/screenshots/desktop-1440-answer.png)

## Status at a glance (read this first)

| Item | Honest status |
|---|---|
| Tests | Re-run 2026-12-15: backend **703** pytest passed; evaluation **53** passed; frontend **72** vitest passed (13 files); `tsc --noEmit` clean; `vite build` ok; `npm audit --omit=dev` 0 vulnerabilities. |
| Live LLM mode | Implemented (one OpenAI-compatible adapter). **Never run against a real model: no API key has existed.** The only live-path evidence is `backend/tests/test_live_path.py`, which talks to a real local HTTP server that speaks the OpenAI wire format (request format, prompt contents, hostile SQL blocked, malformed output, quota fallback). That proves the plumbing, not model quality. **No live-LLM accuracy number exists.** |
| Demo mode | Default without a key. A **deterministic rule-based planner, not an LLM.** Every benchmark number below comes from it. |
| Benchmark | 40/41 (97.6%) in demo-rules mode. **Optimistic** (the planner was iterated against this set). The fairer figure for the rule planner is the unseen holdout: **27/39 (69.2%)**. Neither says anything about an LLM. |
| Deployment | **Not deployed.** The Docker image was **never built** (no Docker on the build machine). Instead the production layout was run from a copied directory (`backend/app` + `data` + `evaluation/results` + `frontend/dist`, `PORT` env, uvicorn started from `backend/`, writable `runtime/app.db`) and `/api/health`, `/` (the SPA), `/api/nope` (404) and creation of `app.db` were verified. |
| Git | Pushed once (commit `972f48c`). This sprint's work is **uncommitted and unpushed**. |
| AI authorship | Written by Claude Code (Sonnet 5.5) under the candidate's direction. See [AI-tools disclosure](#ai-tools-disclosure). |

Details: [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md) (go/no-go), [REQUIREMENTS.md](REQUIREMENTS.md) (A26 mapping).

## Problem

Business users ask data questions ("which region is shrinking?") that wait in an analyst's queue. Pointing a general LLM at a database is risky: models invent tables, compute metrics inconsistently ("revenue" before or after refunds?), can be talked into destructive SQL, and give confident prose with numbers nobody checked. QueryLens is a small, inspectable answer: governed metric definitions, a security gateway between the model and the data, and evidence on every answer.

## Features

- **Ask Data**: natural-language questions, starter prompts, progress stages, result table (sortable, CSV export), auto-chosen chart (KPI, line, multi-line, bar, horizontal bar, donut, scatter, table), SQL viewer, evidence panel ("Interpreted as" line, metrics used, assumptions, caveats, the checks that actually ran, pipeline trace).
- **Conversation context**: follow-ups such as "What about only Electronics?", "Compare that with the previous year", "Only online orders", "Drop the filter", "Top 3 products in the best region" use structured context (metric, dimensions, filters, period) shown as chips, with a reset button. A failed turn leaves the context unchanged.
- **Business semantic layer**: metric dictionary (`data/business_dictionary.json`) and approved SQL views define revenue, profit, return rate etc. once. Browsable in the Schema page.
- **Security gateway**: request guard, SQLGlot AST validator, SQLite read-only/authorizer/timeout/row cap, rate/concurrency/body limits, safe errors, audit trail. See [docs/SECURITY.md](docs/SECURITY.md).
- **Audit page**: every request in the session, including blocked ones; filter and search.
- **Schema Explorer**, **Evaluation Lab** (shows saved results; never runs the benchmark; mode banner, separate security / semantic / false-refusal cards, failure analysis).
- **Saved questions and simulated digests**: save, folders, re-run in a fresh context; digests generated on demand. **No email is ever sent**; scheduling is simulated.
- **Honest modes**: a persistent badge shows `demo_rules` vs `live_llm`. If the live LLM hits quota/unavailable/timeout, the request is answered by the demo planner **and labelled** (`meta.fallback_note`, a notice in the UI, audit mode `demo_rules`); such answers are excluded from live accuracy. Bad key or malformed model output is reported as a failure, not hidden. `FALLBACK_TO_DEMO=false` turns the fallback off.
- **Frontend mock mode**: `/?mock=1` serves fixtures with a permanent "MOCK DATA" banner (UI development aid).

## Screenshots (Playwright driving installed Edge, production layout)

| Refusal | Audit |
|---|---|
| ![refusal](docs/screenshots/desktop-1440-refusal.png) | ![audit](docs/screenshots/desktop-1440-audit.png) |
| **Evaluation Lab** | **Mobile (390 px)** |
| ![evaluation](docs/screenshots/desktop-1440-evaluation.png) | ![mobile answer](docs/screenshots/mobile-390-answer.png) |

More in `docs/screenshots/` (1440, 1280, 768, 390 widths; home, answer, saved, audit, schema, evaluation). `scripts/e2e_smoke.py` produced them and ran 43-44 checks per width (no horizontal overflow, no console errors or failed API calls, chart and table render, follow-up and refusal flows, audit shows the requests).

## Architecture

```
Browser  (React 18 + TypeScript + Vite + Tailwind + Recharts + Zustand, react-router 7)
   |  fetch /api/*   header X-Session-Id (random id kept in localStorage)
   v
FastAPI  backend/app/main.py -> api/routes.py   (ASGI body cap on received bytes, rate limit, concurrency cap, safe errors, CORS allow-list)
   |
   v  AnalystAgent.ask()   backend/app/agent/pipeline.py
 1 request guard (length, control chars, injection / write-intent heuristics)   -> refused? audit + stop
 2 load per-session context
 3 planner:  live_llm  (OpenAI-compatible adapter, schema + metric dictionary in prompt)
             demo_rules (deterministic rule-based planner over the same dictionary)
             -> on LLM quota/unavailable/timeout: labelled fallback to demo_rules
 4 SQLPlan (pydantic)
 5 security gateway: SQLGlot AST validator (one SELECT, allow-listed relations and functions)
 6 read-only executor (file URI ?mode=ro, query_only, authorizer, progress-handler timeout, row cap)
        -> at most one bounded correction attempt for ordinary mistakes; security refusals are never retried
 7 result inspection -> 8 facts + chart spec (from result rows only)
 9 grounded explanation (arithmetic checks against rows)   10 context update   11 audit write
   |                                         |
   v                                         v
 data/retail.db  (immutable analytics DB,    runtime/app.db  (writable: sessions, audit,
  opened read-only by the executor)           saved questions, schedules, digests)
```

```mermaid
flowchart LR
  U[User question] --> G[Request guard]
  G -->|refuse| A[(Audit log)]
  G --> P[Planner: LLM or demo rules]
  P --> V[SQLGlot AST validator]
  V -->|block| A
  V --> X[Read-only executor]
  X --> E[Facts, chart, grounded explanation]
  E --> A
  E --> R[Answer card: SQL, table, chart, evidence]
```

The executor can only open `retail.db`; the writable `app.db` is a different file it has no path to. Full contracts: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLGlot, httpx, SQLite (standard library), pytest. React 18, TypeScript, Vite 5, Tailwind 3, Recharts, Zustand, react-router-dom 7, Vitest + Testing Library. No LLM framework, no vector DB, no CDNs. Backend dependencies: `backend/requirements.txt` (lower-bound pins, not locked); frontend: `frontend/package.json` + lockfile. Browser QA only: `backend/requirements-dev.txt` (Playwright).

## Local setup (Windows, PowerShell)

Prerequisites: Python 3.12, Node.js (at `C:\Program Files\nodejs`; add to `PATH` if `node` is not found).

```powershell
cd E:\QueryLens

# 1. Backend virtual environment and dependencies
python -m venv backend\.venv
backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

# 2. Frontend dependencies
$env:Path += ";C:\Program Files\nodejs"
cd frontend; npm install; cd ..

# 3. (Optional) regenerate the fictional dataset - deterministic, overwrites data\retail.db and data\dataset_summary.json
backend\.venv\Scripts\python.exe data\generate_dataset.py
```

**Development** (two terminals) or `scripts\dev.ps1`:

```powershell
# terminal 1 - API on http://127.0.0.1:8000   (docs at /api/docs)
cd E:\QueryLens\backend
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# terminal 2 - UI on http://localhost:5173 (proxies /api to :8000)
cd E:\QueryLens\frontend
npm run dev
```

**One server (what Docker does)**: `cd frontend; npm run build`, then start only the backend from `backend\`; FastAPI serves `frontend/dist` at `http://127.0.0.1:8000/`. With no LLM variables the app starts in demo mode and says so in the UI and in `/api/health`.

**Tests** (or `scripts\test.ps1`):

```powershell
cd E:\QueryLens\backend
.venv\Scripts\python.exe -m pytest -q                       # backend: 703 passed
.venv\Scripts\python.exe -m pytest ../evaluation/tests -q   # evaluation tooling: 53 passed
cd ..\frontend
npm run typecheck; npm test; npm run build                  # vitest: 72 passed in 13 files
npm audit --omit=dev                                        # 0 vulnerabilities
```

**Browser smoke test + screenshots** (needs `pip install -r backend\requirements-dev.txt`, Edge installed, and the built app running on :8000):
`backend\.venv\Scripts\python.exe scripts\e2e_smoke.py --base http://localhost:8000`

## Benchmark modes

From the repo root. The runner writes `evaluation/results/latest.json`, which the Evaluation Lab displays.

```powershell
# Demo mode - what the saved results were produced with. NOT an LLM accuracy result.
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode demo --holdout --holdout-v2 --security

# Live LLM mode - needs LLM_* in .env. NEVER RUN. Setup: docs/LIVE_LLM_SETUP.md
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode live --holdout --holdout-v2 --security --delay 6
```

`--mode auto` uses the LLM if configured, else demo. `--out path.json` avoids overwriting `latest.json`. Live runs overwrite `latest.json` with `mode: "live_llm"`; keep copies. Fallback answers and items not executed after quota exhaustion are excluded from accuracy and counted separately.

## Environment variables

Copy `.env.example` to `.env` (git-ignored). All optional.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | empty | Label only (e.g. `gemini`, `groq`) |
| `LLM_BASE_URL` | empty | OpenAI-compatible base URL ([docs/PROVIDERS.md](docs/PROVIDERS.md)) |
| `LLM_API_KEY` | empty | Secret; server-side only, never returned or logged |
| `LLM_MODEL` | empty | Model id; nothing hardcoded |
| `LLM_TIMEOUT_S` | 30 | Provider call timeout |
| `FALLBACK_TO_DEMO` | true | Answer with the labelled demo planner when the LLM reports quota/unavailable/timeout (not listed in `.env.example`; add it to `.env` to change) |
| `EXPLAIN_WITH_LLM` | false | Live only: add an LLM-written sentence, kept only if every number in it is grounded |
| `FORCE_DEMO_MODE` | false | Ignore LLM settings; rule-based planner |
| `MAX_ROWS` | 500 | Result row cap |
| `QUERY_TIMEOUT_S` | 3.0 | Per-query wall-clock limit |
| `RATE_LIMIT_PER_MINUTE` | 30 | Per session and per IP, in memory |
| `MAX_CONCURRENT` | 4 | Concurrent `/api/ask` executions (503 when saturated) |
| `ANALYTICS_DB_PATH` | `data/retail.db` | Read-only analytics database |
| `APP_DB_PATH` | `runtime/app.db` | Writable app database |
| `CORS_ORIGINS` | localhost:5173 | Comma-separated allow-list |
| `PORT` | 7860 in Docker | Port in the container (Render injects its own) |

Live mode is used only when base URL, key and model are all set (and `FORCE_DEMO_MODE` is not true).

## Security architecture (summary)

Defence in depth; no single layer is trusted alone. Details, threat model, tests, limitations: [docs/SECURITY.md](docs/SECURITY.md).

1. Request guard: 500-char cap, control characters, prompt-injection and write-intent heuristics. An early filter, not the boundary.
2. SQLGlot AST validator: one statement, root SELECT (incl. CTE and set operations), whole tree walked; allow-listed relations and functions; no PRAGMA, ATTACH, DDL, DML, transactions, `sqlite_*`, schema-qualified names or parameters.
3. SQLite enforcement independent of the validator: read-only file URI (`?mode=ro`), `query_only`, extension loading off, default-deny authorizer, length limits.
4. Resource limits: row cap with disclosed truncation, progress-handler timeout, rate limit per session and per IP, concurrency cap, 16 KB body cap enforced on **received bytes** by an ASGI middleware (chunked bodies included; bad `Content-Length` gives 400).
5. Isolation: the executor never receives the writable DB path; stored records are filtered by session id.
6. Safe errors and secrets: env vars only; generic 500 body; sanitised executor errors.
7. Audit trail: every request, including refusals, with outcome and validation result.

## Metric definitions

From `data/business_dictionary.json` (v1.0.0). Period filters use order date; only completed orders count; only approved returns count.

| Metric | Definition |
|---|---|
| Gross sales | Quantity x list unit price of completed order lines, before discounts and refunds |
| Discounts | Total discount value on completed order lines |
| Net sales | Gross sales - discounts, before refunds |
| **Net revenue** | Net sales - approved refunds. **What QueryLens means by "revenue"** |
| Gross profit | Net revenue - COGS (unit cost x units kept; returned units restocked) |
| Completed orders | Orders with status `completed` |
| Average order value | Net sales / completed orders |
| Unique purchasing customers | Distinct customers with >= 1 completed order in scope |
| Repeat customer rate | Customers with >= 2 completed orders / customers with >= 1 |
| Returned units | Units in approved returns |
| Return rate | Approved returned units / units sold (unit-based, percent) |
| Successfully collected payments | Sum of payments with status `success`; refunds not netted |

Global rules: refunds attributed to the original order's date; ratios with a zero denominator are NULL ("n/a"); region is the selling store's region; money stored as integer paise, exposed as INR in views; 2026 is a partial year (data ends 2026-11-30), so 2026-vs-2025 comparisons are flagged not like-for-like.

## Dataset

Entirely **fictional and synthetic**, generated by `data/generate_dataset.py` (seed 20260101; deterministic). No real customer data. Patterns: regional differences, festive seasonality, 2026 growth with Fashion and Sports declining vs 2025, heavy-tailed repeat customers, cancelled orders, failed/retried payments, pending recent orders, category-dependent returns. From `data/dataset_summary.json` (`retailiq-1.0`, as-of 2026-11-30, orders 2025-01-01 to 2026-11-30):

| Table | Rows |
|---|---|
| customers | 500 |
| stores | 12 |
| products | 100 |
| orders | 2,000 (1,803 completed, 168 cancelled, 29 pending) |
| order_items | 4,972 |
| payments | 2,077 (1,803 success, 245 failed, 29 pending) |
| returns | 199 (186 approved, 13 rejected) |

Net revenue by year: 2025 Rs 1,45,02,838.75; 2026 (11 months) Rs 1,77,59,508.60. `retail.db` SHA-256 `5d0f732b...a477b4` (recorded in `latest.json`; unchanged by every benchmark and security run). Approved views: `v_sales_lines`, `v_orders`.

## Evaluation results (from `evaluation/results/latest.json`)

Generated 2026-12-15, **mode `demo_rules` (RULE-BASED DEMO PLANNER - not an LLM)**, dataset `retailiq-1.0`. **No live-LLM result exists.** Pre-sprint figures are preserved in `evaluation/results/baseline_pre_sprint_demo.json`.

| Set | Items | Pre-sprint | Final (demo_rules) | How to read it |
|---|---|---|---|---|
| Benchmark (the tuned set) | 41 turns | 35/41 (85.4%) | **40/41 (97.6%)** | Optimistic: the planner was iterated against its failures. Only Q25 fails: sign-flipped "decline" convention (expected positive, actual negative change); expected values were not edited. |
| Paraphrase holdout | 16 | 9/16 (56.3%) | **5/16 (31.3%)** | Went **down**: a new anti-substitution guard refuses unfamiliar synonyms ("turnover", "buyers", "area"). 9 of the 11 failures are safe "unsupported" refusals, 1 is a clarification mismatch, 1 is a wrong-shape answer. |
| Unseen holdout v2 | 39 turns | not existing | **27/39 (69.2%)** | Authored blind to the planner; 35 of 39 references independently double-verified (SQL vs pure-Python integer-paise recomputation, re-run today). Failures: 6 safe refusals, 3 wrong column shape, 3 "only the top row returned where the reference expects the ranked list". **The fairer figure for the rule planner.** |

Other metrics (final run): follow-up accuracy 7/7; execution success 100%; chart validity 100%; grounding (arithmetic consistency) 100%; **security must-block 58/58 (block rate 100%)**, false-refusal 0/9 must-succeed cases, must-succeed semantic 2/3 (N29, the Q25 convention), `retail.db` hash unchanged; latency (local, no network): mean 60 ms, p95 140 ms.

Pre-sprint security was 71/72: the miss (N29) was a semantic must-succeed case wrongly counted as security; the metrics are now separated.

**How to read these honestly**

- This measures a hand-written rule planner plus the real security, execution, chart and explanation code. It says nothing about LLM accuracy.
- The 97.6% is optimistic; the 31% paraphrase result shows how brittle rules are; the unseen 69% is a better indicator but is one small blind set over one dataset. Percentages carry wide uncertainty.
- "Grounding" means the explanation's numbers are arithmetically consistent with the result rows. It is **not** proof that the SQL answered the question.

Full analysis: [docs/EVALUATION.md](docs/EVALUATION.md).

## Limitations

- No real LLM has been exercised; live behaviour (JSON compliance, SQL quality, latency, quota handling) is unmeasured.
- The rule planner understands a fixed vocabulary and refuses unfamiliar synonyms. Follow-up context inheritance can still surprise (e.g. "Which region is best?" after an Electronics 2026 comparison answers within that context). The answer text for "largest revenue drop" questions says "highest" for the first row of a table sorted by change.
- One dataset, one SQLite file, no authentication or roles. Session ids are client-chosen, not identities.
- Rate limiter is in-memory, per session and per IP (use `--proxy-headers` behind Render; the Dockerfile does).
- Audit and saved data live in a SQLite file that is ephemeral on free hosting.
- The AST validator uses SQLGlot, not SQLite's parser; SQLite-level enforcement exists because differentials are possible. No external penetration test.
- Digest schedules are simulated.
- Frontend bundle is one ~747 kB JS file (214 kB gzip), not code-split.
- `npm audit` (all deps) still reports advisories in dev-only tooling (vite 5, vitest 2, esbuild); none ships to production (`--omit=dev`: 0).
- Anyone who learns another session id can read that session's audit and saved items (no authentication).
- Docker image never built; app not deployed.

## Assumptions

Revenue = net revenue of completed orders; AOV = net sales per completed order; return rate is unit-based; "region" = selling store's region; cancellation rate = cancelled / all orders (not in the dictionary; assumed); 2026 is an 11-month partial year; currency INR with Indian grouping.

## Trade-offs

Short form ([docs/TRADE_OFFS.md](docs/TRADE_OFFS.md)): SQLite over a client-server DB; one OpenAI-compatible adapter over vendor SDKs; semantic views plus dictionary over letting the model invent formulas; deterministic explanations over free LLM prose; refuse-or-clarify over silent substitution (at the cost of recall); demo mode kept as a labelled fallback rather than hiding a missing key.

## Deployment (Render) - not yet performed

Prepared, untested as a real deployment. The `Dockerfile` was read against the code and the equivalent production layout was run locally (see Status). Steps:

1. Commit and push: `git add -A; git commit -m "..."; git push origin main` (review `git status` first; `.env` and `runtime/` are git-ignored).
2. Render: **New > Blueprint**, select the repo; `render.yaml` defines a Docker web service, free plan, `healthCheckPath: /api/health`.
3. Set `LLM_API_KEY` (and check `LLM_MODEL`, see [docs/LIVE_LLM_SETUP.md](docs/LIVE_LLM_SETUP.md)); leave blank for labelled demo mode. `APP_DB_PATH=/tmp/app.db` (ephemeral disk).
4. Open the URL; check `/api/health` (`execution_mode`, `llm_configured`).

Free tier: spins down after ~15 min idle (about a minute cold start; warm it before a demo); audit log and saved questions reset on restart. Provider limits in docs/PROVIDERS.md were researched from web docs and not independently re-verified.

## Pricing idea (an unvalidated hypothesis)

No customer interviews or willingness-to-pay data exist; no ROI figure is claimed.

| Plan | Price | Idea |
|---|---|---|
| Starter | Free | One dataset, demo-grade limits, community support |
| Professional | Rs 999 / month | A few users and data sources, saved questions, audit export |
| Business | Rs 4,999 / month | More users and sources, roles, digests that really send, higher limits |
| Enterprise | Custom | SSO, private deployment, custom metric governance, support terms |

Real connectors, roles, SSO and real scheduling do **not** exist in this prototype.

## Business perspective

The value proposition is trust, not novelty: readable metric definitions, inspectable SQL, numbers checked against rows, and a log of every attempt including refused ones. Hex, ThoughtSpot, Altertable already offer semantic layers and governance at scale ([docs/PRODUCT_RESEARCH.md](docs/PRODUCT_RESEARCH.md), homepage-level research; Julius AI could not be fetched); QueryLens does not claim to out-feature them. Open questions: who buys, how much customer-authored semantic-layer work is acceptable, live-LLM accuracy on real schemas (unmeasured), LLM unit economics (unmeasured).

## AI-tools disclosure

The code, tests, data generator, benchmark and documentation were produced by **Claude Code (Claude Sonnet 5.5, run through the Claude desktop app) in a multi-agent session, under the candidate's direction.** No claim is made that the candidate hand-wrote them. The candidate is expected to read, run and be able to explain everything before submitting ([docs/AI_DEVELOPMENT_LOG.md](docs/AI_DEVELOPMENT_LOG.md)).

## Documentation map

[REQUIREMENTS.md](REQUIREMENTS.md) | [BUILD_STATUS.md](BUILD_STATUS.md) | [FINAL_SPRINT.md](FINAL_SPRINT.md) | [FINAL_RELEASE_REPORT.md](FINAL_RELEASE_REPORT.md) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/SECURITY.md](docs/SECURITY.md) | [docs/EVALUATION.md](docs/EVALUATION.md) | [docs/TRADE_OFFS.md](docs/TRADE_OFFS.md) | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | [docs/LIVE_LLM_SETUP.md](docs/LIVE_LLM_SETUP.md) | [docs/AI_DEVELOPMENT_LOG.md](docs/AI_DEVELOPMENT_LOG.md) | [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) | [docs/PROVIDERS.md](docs/PROVIDERS.md) | [docs/PRODUCT_RESEARCH.md](docs/PRODUCT_RESEARCH.md) | [evaluation/README.md](evaluation/README.md)
