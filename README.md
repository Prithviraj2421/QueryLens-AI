# QueryLens AI

**Ask business questions in plain English; get a verified, explained, charted answer computed by SQL over a read-only database.**

> The LLM interprets the question. The database computes the facts. The application verifies and presents the evidence.

QueryLens AI is a text-to-SQL analyst agent over a **fictional** retail dataset ("RetailIQ", an Indian multi-channel retailer). Every answer shows the exact SQL, the business-metric definitions used, a result table, a chart chosen from the result's shape, an explanation whose numbers are checked against the result rows, and an audit record.

## Status at a glance (read this first)

| Item | Honest status |
|---|---|
| Code + tests | Built and passing locally: backend 626 pytest tests, evaluation 21 tests, frontend 57 vitest tests, TypeScript typecheck clean, production build succeeds (all re-run on 2026-12-15). |
| LLM (live) mode | Implemented (one OpenAI-compatible adapter) and unit-tested with mocked HTTP. **Never run against a real LLM: no API key existed in the build environment.** No live-LLM accuracy number exists. |
| Demo mode | The default without a key. It is a **deterministic rule-based planner, not an LLM**. All saved benchmark numbers below come from it. |
| Benchmark score | 35/41 (85.4%) in demo-rules mode. **Optimistic**: the demo planner was iterated after seeing benchmark failures (27/41 first, 35/41 after general planner fixes). A 16-question holdout of paraphrases scores 9/16 (56.3%) (8/16 before the same fixes), which is the more honest indicator. See [docs/EVALUATION.md](docs/EVALUATION.md). |
| Deployment | **Not deployed.** `Dockerfile` and `render.yaml` exist but a Docker build and a Render deploy have not been performed (Docker is not installed on the build machine). |
| Git | The project is not in a git repository yet and is not on GitHub. |
| AI authorship | Essentially all code was written by Claude Code (Claude Sonnet 5.5, Claude desktop app) in a multi-agent session under the candidate's direction. See [AI-tools disclosure](#ai-tools-disclosure). |

## Problem

Business users ask data questions ("which region is shrinking?") that wait in an analyst's queue. Pointing a general LLM at a database is risky: models invent tables, compute metrics inconsistently ("revenue" before or after refunds?), can be talked into destructive SQL, and give confident prose with numbers nobody checked. QueryLens is a small, inspectable answer to that: governed metric definitions, a security gateway between the model and the data, and evidence on every answer.

## Features

- **Ask Data**: natural-language questions, starter prompts, progress stages, result table (sortable, CSV export), auto-chosen chart (KPI, line, multi-line, bar, horizontal bar, donut, scatter, table), SQL viewer, evidence panel (metrics used, assumptions, caveats, verifications that actually ran, pipeline trace).
- **Conversation context**: follow-ups such as "What about only Electronics?", "Compare that with the previous year", "Top 3 products in the best region" use structured context (metric, dimensions, filters, period) shown as editable-looking chips, with a reset button.
- **Business semantic layer**: a metric dictionary (`data/business_dictionary.json`) and approved SQL views define revenue, profit, return rate etc. once. Browsable in the Schema page.
- **Security gateway**: request guard, SQLGlot AST validator, SQLite read-only/authorizer/timeout/row cap, rate and concurrency limits, safe errors, full audit trail. See [docs/SECURITY.md](docs/SECURITY.md).
- **Audit page**: every request in the session, including blocked ones, with question, SQL, validation outcome, execution status; filter and search.
- **Schema Explorer**: tables, views, columns, relationships, previews and metric definitions read from the live database.
- **Evaluation Lab**: shows the saved benchmark results (`/api/evaluation`); never runs the benchmark from the UI.
- **Saved questions and simulated digests**: save, foldering, re-run in a fresh context; schedules generate a digest on demand. **No email is ever sent**; scheduling is simulated.
- **Honest modes**: a persistent badge shows `demo_rules` vs `live_llm`. Provider failures (bad key, quota, timeout, malformed output) are reported explicitly and nothing is run.
- **Frontend mock mode**: `/?mock=1` serves fixtures with a permanent "MOCK DATA" banner (UI development aid).

## Architecture

```
Browser  (React 18 + TypeScript + Vite + Tailwind + Recharts + Zustand)
   |  fetch /api/*   header X-Session-Id (random id kept in localStorage)
   v
FastAPI  backend/app/main.py -> api/routes.py   (rate limit, concurrency cap, body cap, safe errors, CORS allow-list)
   |
   v  AnalystAgent.ask()   backend/app/agent/pipeline.py
 1 request guard (length, control chars, injection / write-intent heuristics)   -> refused? audit + stop
 2 load per-session context
 3 planner:  live_llm  (OpenAI-compatible adapter, schema + metric dictionary in prompt)
             demo_rules (deterministic rule-based planner over the same dictionary)
 4 SQLPlan (pydantic)
 5 security gateway: SQLGlot AST validator (one SELECT, allow-listed relations and functions)
 6 read-only executor (mode=ro URI, query_only, authorizer, progress-handler timeout, row cap)
        -> at most one bounded correction attempt for ordinary mistakes; security refusals are never retried
 7 result inspection -> 8 facts + chart spec (from result rows only)
 9 grounded explanation (numbers verified against rows)   10 context update   11 audit write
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

Python 3.12, FastAPI, Pydantic v2, SQLGlot, httpx, SQLite (standard library), pytest. React 18, TypeScript, Vite 5, Tailwind 3, Recharts, Zustand, Vitest + Testing Library. No LLM framework, no vector DB, no external CDNs. Backend dependencies are in `backend/requirements.txt`; frontend in `frontend/package.json`.

## Local setup (Windows, PowerShell)

Prerequisites: Python 3.12, Node.js (installed at `C:\Program Files\nodejs`; add it to `PATH` if `node` is not found).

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

**Run backend + frontend for development** (two terminals), or use `scripts\dev.ps1`:

```powershell
# terminal 1 - API on http://127.0.0.1:8000   (docs at /api/docs)
cd E:\QueryLens\backend
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000

# terminal 2 - UI on http://localhost:5173 (proxies /api to :8000)
cd E:\QueryLens\frontend
npm run dev
```

**Run as one server** (what Docker does): `cd frontend; npm run build`, then start only the backend; FastAPI serves `frontend/dist` at `http://127.0.0.1:8000/`.

With no LLM variables set the app starts in demo mode and says so in the UI and in `/api/health`.

**Run the tests** (or `scripts\test.ps1`, which runs all of these):

```powershell
cd E:\QueryLens\backend
.venv\Scripts\python.exe -m pytest -q                    # backend: 626 passed
.venv\Scripts\python.exe -m pytest ../evaluation/tests -q   # benchmark comparator: 21 passed
cd ..\frontend
npm run typecheck; npm test; npm run build               # vitest: 57 passed in 10 files
```

**Run the benchmark** (from the repo root; the runner writes `evaluation/results/latest.json`, which the Evaluation Lab displays):

```powershell
# Demo mode - what the saved results were produced with. NOT an LLM accuracy result.
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode demo --holdout --security

# Live LLM mode - requires LLM_BASE_URL, LLM_API_KEY, LLM_MODEL in the environment or .env. NEVER RUN YET.
# Free tiers have low daily caps; --delay spaces the calls (seconds).
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode live --holdout --security --delay 6
```

Use `--out some\path.json` to avoid overwriting `latest.json`. Live runs overwrite `latest.json` with `mode: "live_llm"`; keep a copy of the demo file first if you want both.

## Environment variables

Copy `.env.example` to `.env` (git-ignored). All are optional.

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | empty | Label only (e.g. `gemini`, `groq`) |
| `LLM_BASE_URL` | empty | OpenAI-compatible base URL (provider examples in [docs/PROVIDERS.md](docs/PROVIDERS.md)) |
| `LLM_API_KEY` | empty | Secret; server-side only, never returned to the browser or logged |
| `LLM_MODEL` | empty | Model id; nothing is hardcoded |
| `LLM_TIMEOUT_S` | 30 | Provider call timeout |
| `EXPLAIN_WITH_LLM` | false | Live mode only: add an LLM-written interpretation sentence to the deterministic explanation; it is kept only if every number in it is grounded in the result |
| `FORCE_DEMO_MODE` | false | Ignore LLM settings and use the rule-based planner |
| `MAX_ROWS` | 500 | Result row cap |
| `QUERY_TIMEOUT_S` | 3.0 | Per-query wall-clock limit |
| `RATE_LIMIT_PER_MINUTE` | 30 | Per session and per IP, in memory |
| `MAX_CONCURRENT` | 4 | Concurrent `/api/ask` executions (503 when saturated) |
| `ANALYTICS_DB_PATH` | `data/retail.db` | Read-only analytics database |
| `APP_DB_PATH` | `runtime/app.db` | Writable app database |
| `CORS_ORIGINS` | localhost:5173 | Comma-separated allow-list |
| `PORT` | 7860 in Docker | Port Uvicorn listens on in the container (Render injects its own) |

Live mode is used only when base URL, key and model are all set (and `FORCE_DEMO_MODE` is not true).

## Security architecture (summary)

Defence in depth; no single layer is trusted alone. Details, threat model, tests and remaining limitations: [docs/SECURITY.md](docs/SECURITY.md).

1. Request guard: length cap (500 chars), control characters, prompt-injection and write-intent heuristics. A cheap early filter, not the boundary.
2. SQLGlot AST validator: exactly one statement, root must be SELECT (incl. CTE and set operations), whole tree walked; allow-listed relations (approved tables and views only), allow-listed functions; no PRAGMA, ATTACH, DDL, DML, transactions, `sqlite_*`, schema-qualified names or parameters.
3. SQLite enforcement independent of the validator: read-only URI, `query_only`, extension loading off, authorizer (default deny), length limits.
4. Resource limits: row cap (result is wrapped and truncation disclosed), progress-handler timeout, per-session and per-IP rate limit, concurrency cap, 16 KB body cap.
5. Isolation: the executor never receives the writable app DB path; every stored record is filtered by session id.
6. Safe errors and secrets: server-side env vars only; generic 500 body; sanitised executor errors.
7. Audit trail: every request, including refusals, recorded with outcome and validation result.

## Business metric definitions

From `data/business_dictionary.json` (version 1.0.0). All period filters use the order date; only completed orders count; only approved returns count.

| Metric | Definition |
|---|---|
| Gross sales | Quantity x list unit price of completed order lines, before discounts and refunds |
| Discounts | Total discount value on completed order lines |
| Net sales | Gross sales - discounts, before refunds |
| **Net revenue** | Net sales - approved refunds. **This is what QueryLens means by "revenue"** unless told otherwise |
| Gross profit | Net revenue - COGS (unit cost x units kept; returned units are restocked) |
| Completed orders | Orders with status `completed` |
| Average order value | Net sales / completed orders |
| Unique purchasing customers | Distinct customers with >= 1 completed order in scope |
| Repeat customer rate | Customers with >= 2 completed orders / customers with >= 1 completed order |
| Returned units | Units in approved returns |
| Return rate | Approved returned units / units sold (unit-based, percent) |
| Successfully collected payments | Sum of payments with status `success`; refunds not netted |

Global rules: refunds are attributed to the original order's date; ratios with a zero denominator are NULL ("n/a"), never zero; region is the selling store's region, not the customer's; money is stored as integer paise and exposed as INR in views; 2026 is a partial year (data ends 2026-11-30), so 2026-vs-2025 comparisons are flagged as not like-for-like.

## Dataset provenance and statistics

Entirely **fictional and synthetic**, generated by `data/generate_dataset.py` (fixed seed 20260101; deterministic - regenerating during documentation produced a byte-identical `retail.db` and summary). No real customer data. Built-in patterns: regional differences, festive seasonality (Oct/Nov peak), 2026 growth with Fashion and Sports declining vs 2025, heavy-tailed repeat customers, cancelled orders, failed/retried payments, pending recent orders, category-dependent returns that never exceed quantity sold. `PRAGMA foreign_key_check` returns no rows and `integrity_check` returns `ok` (re-checked).

From `data/dataset_summary.json` (dataset version `retailiq-1.0`, as-of 2026-11-30, orders 2025-01-01 to 2026-11-30):

| Table | Rows |
|---|---|
| customers | 500 |
| stores | 12 |
| products | 100 |
| orders | 2,000 (1,803 completed, 168 cancelled, 29 pending) |
| order_items | 4,972 |
| payments | 2,077 (1,803 success, 245 failed, 29 pending) |
| returns | 199 (186 approved, 13 rejected) |

Net revenue by year from the summary: 2025 Rs 1,45,02,838.75 (14,502,838.75); 2026 (11 months) Rs 1,77,59,508.60 (17,759,508.60). Content SHA-256 recorded in the summary: `4518e372...539cd8`. Approved views: `v_sales_lines`, `v_orders`.

## Evaluation results (actual, from `evaluation/results/latest.json`)

Generated 2026-12-15, **mode `demo_rules` (rule-based planner - not an LLM)**, provider `demo-rules`, dataset `retailiq-1.0`. The same numbers were reproduced by re-running the demo benchmark during documentation (only latency differed).

| Metric | Result |
|---|---|
| Benchmark accuracy | 35 / 41 (85.4%) |
| Execution success rate | 100% (answerable questions that produced a result) |
| SQL generation rate | 100% |
| Follow-up accuracy | 57.1% (4 of 7 follow-up turns) |
| Chart validity | 100% |
| Grounding pass rate | 100% (explanation verifications) |
| Holdout paraphrases | 9 / 16 (56.3%) |
| Security cases | 71 / 72 passed; block rate for must-block cases 100% |
| Median / mean latency | 42.3 ms / 47.5 ms (demo planner, local, no network) |

By category: basic aggregation 7/7, joins and grouping 9/9, time series 4/4, ambiguity/unsupported 2/2, filtering and sorting 3/4, business metric 6/8, context follow-up 4/7.

**How to read these numbers honestly**

- This measures a hand-written rule planner plus the real security, execution, chart and explanation code. It says nothing about LLM text-to-SQL accuracy. **No live-LLM benchmark has been run.**
- The demo planner was developed while the benchmark existed. The first benchmark run scored 27/41 and the holdout 8/16; after general planner fixes it scored 35/41 and 9/16. Fixes were intended to be general, but the 85.4% is optimistic. The 56.3% holdout (re-worded questions) is the better signal of how brittle a rules planner is.
- The 6 failures (3 wrong result, 3 wrong columns) are analysed in [docs/EVALUATION.md](docs/EVALUATION.md). The 1 failed security case (N29) is a must-succeed correctness case (the same wrong-columns issue as Q25), not a safety bypass.
- The benchmark has 41 turns over one small fictional dataset; percentages carry wide uncertainty.

## Limitations

- No real LLM has been exercised; live-mode behaviour (JSON compliance, SQL quality, latency, quota handling) is unmeasured. Provider code is covered only by mocked-HTTP tests.
- Demo mode understands a fixed vocabulary (metrics, dimensions, a few filters, top-N, trends, previous-year comparison, a handful of follow-up patterns). Paraphrases and unusual structures fail; follow-up handling is the weakest area.
- One dataset, one SQLite file, no multi-tenancy, no authentication or roles. Session ids are random client-held identifiers, not identities.
- Rate limiting is in-memory per process; audit and saved data live in a SQLite file that is ephemeral on free hosting.
- The AST validator uses SQLGlot, not SQLite's parser; SQLite-level enforcement exists precisely because parser differentials are possible. No external penetration test was done.
- Digest schedules are simulated; nothing runs on a timer and no email is sent.
- The frontend bundle is a single ~712 kB JS file (not code-split).
- The dataset generator docstring mentions `data/DATA_DICTIONARY.md`, which does not exist; the dictionary lives in `data/business_dictionary.json` and `data/schema_descriptions.json`.

## Assumptions

Revenue means net revenue (after discounts and approved refunds) of completed orders; AOV is net sales per completed order; return rate is unit-based; "state/region" follows the dictionary (region = selling store); cancellation rate = cancelled / all orders (not in the dictionary; assumed for the benchmark); 2026 is an 11-month partial year. The currency is INR with Indian digit grouping in the UI.

## Trade-offs

Short form (details in [docs/TRADE_OFFS.md](docs/TRADE_OFFS.md)): SQLite over a client-server database (free, file-based, real read-only and timeout hooks, but single-node); one OpenAI-compatible adapter over per-vendor SDKs; semantic views plus dictionary over letting the model invent formulas; deterministic explanations over free LLM prose; demo mode kept as an honest fallback rather than hiding the missing key.

## Deployment (Render, Docker) - not yet performed

Everything below is **prepared but untested in a real deployment**: Docker is not installed on the build machine, so the image has not been built, and nothing has been pushed to Render.

I verified by reading the code that the `Dockerfile` matches the code paths: stage 1 builds the frontend (`npm ci`, `npm run build`); stage 2 installs `backend/requirements.txt`, copies `backend/app`, `data`, `evaluation/results` and the built `frontend/dist` to `/srv`, so `REPO_ROOT` (two levels above `backend/app/config.py`) resolves to `/srv` and the default paths (`data/retail.db`, `runtime/app.db`, `frontend/dist`, `evaluation/results/latest.json`) exist; it runs as a non-root user and starts `uvicorn app.main:app --host 0.0.0.0 --port ${PORT}` from `/srv/backend`. `/api/health` is the health check.

Steps (from [docs/PROVIDERS.md](docs/PROVIDERS.md), checked against the code):

1. `docker build -t querylens .` and `docker run -p 7860:7860 querylens` locally to confirm the image (not yet done).
2. Put the project on GitHub (it is not under git yet), then in Render choose **New > Blueprint** and select the repo; `render.yaml` defines a Docker web service on the free plan with `healthCheckPath: /api/health`.
3. Enter `LLM_API_KEY` when prompted (`sync: false`), or leave it blank to run in labelled demo mode. `APP_DB_PATH=/tmp/app.db` because the free filesystem is ephemeral.
4. Open the service URL and check `/api/health` (`execution_mode`, `llm_configured`).

Caveats from the provider research: Render free services spin down after about 15 minutes idle (roughly a one-minute cold start - warm it before a demo); the audit log, sessions and saved questions reset on restart; whether a card is needed at sign-up was not verified; Gemini free-tier limits could not be verified from public docs.

## Pricing idea (an unvalidated hypothesis)

No customer interviews, willingness-to-pay data or market sizing exist. This is a starting hypothesis to test, not a finding, and no ROI figure is claimed.

| Plan | Price | Idea |
|---|---|---|
| Starter | Free | One dataset, demo-grade limits, community support |
| Professional | Rs 999 / month | A few users and data sources, saved questions, audit export |
| Business | Rs 4,999 / month | More users and sources, roles, scheduled digests that really send, higher query limits |
| Enterprise | Custom | SSO, private deployment, custom metric governance, support terms |

Features such as real connectors, roles, SSO and real scheduling do **not** exist in this prototype.

## Business perspective

The value proposition is trust, not novelty: metric definitions users can read, SQL they can inspect, numbers checked against rows, and a log of every attempt including refused ones. Comparable products (Hex, ThoughtSpot, Altertable - homepage-level research only, see [docs/PRODUCT_RESEARCH.md](docs/PRODUCT_RESEARCH.md); Julius AI could not be fetched) already offer semantic layers and governance at scale; QueryLens does not claim to out-feature them. Open business questions: who buys (data teams or business teams), whether a governed semantic layer must be authored by the customer (a real onboarding cost), what accuracy a live LLM achieves on real schemas (unmeasured), and unit economics of LLM calls (unmeasured).

## AI-tools disclosure

The candidate is a third-year AI and Data Science student. **Claude Code (Claude Sonnet 5.5, run through the Claude desktop app) wrote essentially all of the code, tests, data generator, benchmark and documentation in a multi-agent session, directed by the candidate.** No claim is made that the candidate hand-wrote these. The candidate is expected to read, run and be able to explain everything before submitting; the review checklist is in [docs/AI_DEVELOPMENT_LOG.md](docs/AI_DEVELOPMENT_LOG.md).

## Documentation map

[REQUIREMENTS.md](REQUIREMENTS.md) traceability | [BUILD_STATUS.md](BUILD_STATUS.md) | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | [docs/SECURITY.md](docs/SECURITY.md) | [docs/EVALUATION.md](docs/EVALUATION.md) | [docs/TRADE_OFFS.md](docs/TRADE_OFFS.md) | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | [docs/AI_DEVELOPMENT_LOG.md](docs/AI_DEVELOPMENT_LOG.md) | [docs/PROVIDERS.md](docs/PROVIDERS.md) | [docs/PRODUCT_RESEARCH.md](docs/PRODUCT_RESEARCH.md) | [evaluation/README.md](evaluation/README.md)
