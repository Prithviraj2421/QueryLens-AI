# FINAL RELEASE REPORT - QueryLens AI (2026-12-15)

Scope: A26 "Text-to-SQL Data Analyst Agent with Charts". Every figure below was re-run or read from a saved file on 2026-12-15; where a figure comes from the sprint notes rather than a re-run, it says so.

## Recommendation (summary)

**NO-GO for submission as it stands; GO on engineering quality.** Four items block a complete A26 submission and all need the candidate: (1) a live-LLM key and a real run (the brief is about an LLM-driven agent and none has ever been run), (2) deployment of a live demo link, (3) the 3-minute demo video, (4) commit and push of this sprint's work. Details in the last section.

## 1. Implemented functionality

Ask Data page with SQL viewer, evidence panel ("Interpreted as", metrics used, assumptions, caveats, checks that actually ran, trace); result table with CSV export; auto charts (KPI, line, multi-line, bar, hbar, donut, scatter, table); structured conversation context with chips and reset; metric dictionary and approved views; security gateway (request guard, SQLGlot AST validator, read-only SQLite with authorizer, timeout, row cap, body/rate/concurrency limits); audit log page; Schema Explorer; Evaluation Lab; saved questions with folders; simulated digests; labelled demo mode and labelled fallback; mock mode for UI development.

## 2. Requirement matrix (A26)

Full table with locations and verification: [REQUIREMENTS.md](REQUIREMENTS.md).

| Requirement | Status |
|---|---|
| Schema-aware NL-to-SQL | Implemented, rule-based mode only measured; live LLM **Blocked: needs credential** |
| Read-only guardrails (writes/DDL, row limits, timeout) | Implemented + tested |
| Result table + auto chart | Implemented + tested |
| Plain-English explanation | Implemented + tested (deterministic) |
| Follow-ups with context | Implemented + tested; rule-based mode only measured |
| Query audit log | Implemented + tested |
| Accuracy test set with expected results | Implemented, rule-based mode only measured (41 + 16 + 39 questions; live run **Blocked: needs credential**) |
| Data / 30 questions with expected answers | Implemented (generated dataset; 41 benchmark turns) |
| Bonus: saved questions, simulated digests, CSV export | Implemented + tested (digests simulated) |
| Deliverables: repo, live link, video | Repo: pushed earlier, sprint work unpushed; live link: **Not done**; video: **Not done** |
| README (setup, assumptions, trade-offs, pricing, AI disclosure) | Done |

## 3. Live LLM integration status

**Blocked on a key.** Implementation: one OpenAI-compatible adapter (`backend/app/providers/openai_compat.py`), env-only config (`LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`), strict parsing into a pydantic `SQLPlan`, error mapping (401/403 missing key, 429 quota, 5xx/connect unavailable, timeout, malformed output), labelled fallback to the rule planner on quota/unavailable/timeout (`FALLBACK_TO_DEMO`, default true). Wire-level evidence: `backend/tests/test_live_path.py` (5 tests; real HTTP against a local fake OpenAI-style server: request format, prompt contents without benchmark material, hostile SQL from the "model" blocked, malformed output, 429 fallback). **No real model has ever been called.** Setup steps: [docs/LIVE_LLM_SETUP.md](docs/LIVE_LLM_SETUP.md).

## 4. Actual live results

**None.** No live accuracy, latency, JSON-compliance or quota numbers exist. Anything labelled live in the UI or the docs refers to capability, not measurement.

## 5. Demo-mode results (`evaluation/results/latest.json`, mode `demo_rules`, rule-based planner, NOT an LLM)

Read from the saved file; the benchmark was not re-run during documentation.

| Set | Pre-sprint (`baseline_pre_sprint_demo.json`) | Final |
|---|---|---|
| Benchmark (41 turns; tuned) | 35/41 (85.4%) | **40/41 (97.6%)** |
| Follow-up turns (7) | 4/7 | 7/7 |
| Paraphrase holdout (16) | 9/16 (56.3%) | **5/16 (31.3%)** |
| Unseen holdout v2 (39; blind) | n/a | **27/39 (69.2%)** |
| Security must-block | 71/72 combined entries (miss N29 was a semantic case) | **58/58**, block rate 100% |
| False refusals (must-succeed) | not separated | 0/9 |
| Latency mean / p95 | 47.5 ms mean (pre-sprint median 42.3) | 60.1 ms / 140.3 ms |

Interpretation: 97.6% is optimistic (the planner was iterated against this set). The paraphrase holdout fell because the new anti-substitution guard refuses unfamiliar synonyms (9 of the 11 failures are safe "unsupported" refusals, 1 clarification mismatch, 1 wrong-shape answer). The unseen 69.2% (35 of its 39 references independently double-verified; `verify_holdout_v2.py` re-run today) is the fairer figure for the rule planner. Remaining benchmark failure: Q25 (sign convention of "decline"); expected values were not edited. Unseen failures: 6 safe refusals, 3 wrong column shape (one wrong-intent), 3 top-1-instead-of-ranked-list. Full analysis: [docs/EVALUATION.md](docs/EVALUATION.md).

## 6. Security results

Must-block 58/58 (25 natural-language + 33 direct SQL), contained 4/4, false-refusal 0/9, `retail.db` SHA-256 unchanged before/after (`5d0f732b...a477b4`). Independent audit earlier on 2026-12-15 found every write/metadata/stacked/function/resource attack blocked or bounded. Sprint fixes: ASGI body cap on received bytes (chunked bodies), invalid audit `status` -> 422, bad `Content-Length` -> 400, non-additive totals suppressed. Not covered: no external pen test, no fuzzing, no real-LLM adversarial run, rate limiter/concurrency cap without automated tests, no authentication. Secrets scan: a pattern search for key-like strings found only a test fixture string in `backend/tests/test_store.py`; no `.env` file exists; `.env` and `runtime/` are git-ignored. Details: [docs/SECURITY.md](docs/SECURITY.md).

## 7. Test results (commands run 2026-12-15)

| Suite | Command | Result |
|---|---|---|
| Backend | `cd backend; .venv\Scripts\python.exe -m pytest -q` | **703 passed**, 1 deprecation warning (starlette TestClient/httpx), 55 s |
| Evaluation tooling | `cd backend; .venv\Scripts\python.exe -m pytest ../evaluation/tests -q` | **53 passed** |
| Frontend tests | `$env:Path += ';C:\Program Files\nodejs'; cd frontend; npm test` | **72 passed** in 13 files |
| Typecheck | `npm run typecheck` | clean |
| Build | `npm run build` | ok; JS 747 kB (214 kB gzip), CSS 29 kB |
| Dependency audit (prod) | `npm audit --omit=dev` | **0 vulnerabilities** (react-router-dom 7.18.7) |
| Holdout v2 references | `backend\.venv\Scripts\python.exe evaluation\verify_holdout_v2.py` | 39 questions, 35 independently verified |

## 8. Defects fixed this sprint

Q09 (default `LIMIT 10` on a "highest first" list; now all 22 rows); S2-T2/S2-T3 ("best-performing region" back-reference); silent substitution (customers created in a year, records in the returns table, refunds, deleted orders, discount rate, year 2031 NULL row, previous-year outside the data window, contact fields) now unsupported or clarification; filter-only follow-up keeps the metric ("Only online orders"); "drop the filter"; context unchanged after failed turns; chunked body cap enforced on received bytes; invalid audit status 422; bad `Content-Length` 400; non-additive totals suppressed for distinct-count columns; labelled fallback on LLM quota/unavailable/timeout; react-router-dom 6.30.6 -> 7.18.7; comparator alias matching with negative tests; security metrics split into must-block / false-refusal / semantic.

## 9. Remaining issues

**Submission blockers (need the candidate):**
1. Live LLM never run (needs a free-tier key; `docs/LIVE_LLM_SETUP.md`).
2. No deployed live demo link.
3. No 3-minute demo video.
4. Sprint work uncommitted and unpushed; repo link must be confirmed to open without access requests.

**Important, non-blocking:**
- Rule planner limits (paraphrase 31%, unseen 69%); a silent wrong-intent answer still occurs (e.g. holdout H06, H01).
- Follow-up inheritance can still surprise ("Which region is best?" after an Electronics 2026 comparison stays in that context).
- Checks on an answer are arithmetic consistency, not proof of correctness. The answer sentence for "largest drop" tables says "highest for ..." (Q25 case).
- Q25 convention mismatch.
- Docker image never built; production layout verified without Docker instead.
- Rate limiter in-memory per session/IP (needs `--proxy-headers` behind Render; present in the Dockerfile CMD, unverified on Render); no automated test for the limiter or the 503 cap; no authentication; session ids are client-chosen.
- `render.yaml` and `docs/PROVIDERS.md` model names (e.g. `gemini-3.5-flash-lite`) come from research not independently re-verified; copy the current name at sign-up.
- `.env.example` lacks `FALLBACK_TO_DEMO`.

**Optional:**
- Dev-only npm advisories (vite 5 / vitest 2 / esbuild) in `npm audit` (all deps); not shipped.
- Single 747 kB JS bundle (not code-split).
- `data/generate_dataset.py` mentions a non-existent `data/DATA_DICTIONARY.md`.
- Real digests/email, auth, more datasets (not required by A26).

## 10. Browser QA results

`scripts/e2e_smoke.py` (Playwright driving installed Edge; `backend/requirements-dev.txt`) against the production-layout server at widths 1440, 1280, 768, 390: 43-44 checks per width (from the sprint run; not repeated while documenting), no horizontal overflow, no console errors or failed API calls, chart and table render, follow-up and refusal flows work, the audit page shows the requests. 25 screenshots exist in `docs/screenshots/` (verified present; five are embedded in the README). No systematic accessibility audit.

## 11. Frontend improvements

Truthful "Checks performed" list (only checks that ran), "Interpreted as" line, persistent mode badge, fallback notice, Evaluation Lab mode banner with separate security / semantic / false-refusal cards and failure analysis, responsive layout verified at four widths, react-router 7.

## 12. Git status

`git log --oneline`: `972f48c QueryLens AI: secure text-to-SQL analyst with charts, audit log, benchmark and docs`, `2a2660c Initial commit`. Remote `origin` = https://github.com/Prithviraj2421/QueryLens-AI.git. `git status --short | wc -l` gave 68 entries (this includes the documentation files written in this pass): modified backend (agent, config, context, main, schemas, providers), backend tests, evaluation runner/compare/results/README, most frontend components/pages/store/types, `package.json` + lockfile; one staged deletion (`frontend/src/components/eval/SummaryTiles.tsx`); untracked new files: `FINAL_SPRINT.md`, `FINAL_RELEASE_REPORT.md`, `docs/LIVE_LLM_SETUP.md`, `docs/screenshots/`, `backend/requirements-dev.txt`, `backend/tests/test_live_path.py`, `backend/tests/test_semantic_reliability.py`, `evaluation/holdout_v2.json`, `reference_queries_v2.sql`, `verify_holdout_v2.py`, `results/baseline_pre_sprint_demo.json`, `evaluation/tests/test_runner_logic.py`, new frontend lib/components and tests, `scripts/e2e_smoke.py`. Nothing has been committed or pushed in this sprint.

## 13. Deployment status

**Not deployed. Docker image never built.** The production layout was run from a copied directory instead (health, SPA, 404, `app.db` creation verified). Manual steps:

1. Review and commit: `cd E:\QueryLens; git status --short` (confirm no `.env`), `git add -A`, `git commit -m "Final sprint: ..."`.
2. Push: `git push origin main` (the earlier push already created the remote; confirm the repo is public).
3. Optional local Docker check if Docker becomes available: `docker build -t querylens .; docker run -p 7860:7860 querylens`, then open http://127.0.0.1:7860/api/health.
4. Render: **New > Blueprint**, select the repo (`render.yaml`: Docker web service, free plan, `healthCheckPath: /api/health`).
5. Environment variables: `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL` (verified current model id), `LLM_API_KEY` (`sync: false`, entered in the dashboard, never committed), `APP_DB_PATH=/tmp/app.db`, optional `FALLBACK_TO_DEMO`.
6. Check `https://<service>.onrender.com/api/health` shows `status: ok` and the expected `execution_mode`.
7. Expect a cold start of about a minute after ~15 minutes idle on the free tier; warm the URL before recording. `app.db` (audit, saved questions) is ephemeral and resets on restart or redeploy.

## 14. Exact remaining commands (candidate)

```powershell
# 1. live key -> .env (see docs/LIVE_LLM_SETUP.md), then:
cd E:\QueryLens
Copy-Item evaluation\results\latest.json evaluation\results\demo_final_demo_rules.json
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode live --holdout --holdout-v2 --security --delay 6
# 2. update README / docs/EVALUATION.md / REQUIREMENTS.md with the real live numbers, then commit and push
git status --short; git add -A; git commit -m "Live LLM results and docs"; git push origin main
# 3. deploy on Render (section 13), set env vars, check /api/health
# 4. record the video from docs/DEMO_SCRIPT.md; add video and live links to README
```

## 15. Estimated remaining effort

Roughly 3-5 hours of candidate time, excluding provider sign-up delays and quota waits: key and smoke test 30-45 min; live benchmark 30-90 min (paced, quota-dependent, possibly across two days on free tiers); writing up live results 30 min; Render deploy and verification 45-60 min; video recording and editing 60-90 min; commit/push and link checks 15 min. This is an estimate, not a measurement.

## 16. Go / no-go

- **Engineering quality: GO.** 703 + 53 + 72 tests pass, typecheck clean, 0 production npm vulnerabilities, security must-block 58/58 with DB hash unchanged, production layout verified, honest reporting of tuned vs unseen results.
- **Submission: NO-GO until** (1) a real live-LLM run exists (the central A26 capability is otherwise only wire-tested), (2) a live demo link works, (3) the demo video exists, (4) the work is committed and pushed and links open without access requests. If a live key truly cannot be obtained, the fallback is to submit with demo mode clearly labelled and the LLM claim stated as "implemented, wire-tested, not run against a real model".
