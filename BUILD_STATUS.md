# BUILD_STATUS

Last updated: 2026-12-15. Only facts that were executed or read in code are listed.

## Verified results (run 2026-12-15)
- Backend: `pytest -q` in `backend/` -> **626 passed**, 1 deprecation warning (starlette/httpx TestClient). Benchmark comparator: `pytest ../evaluation/tests -q` -> **21 passed**.
- Frontend: `tsc --noEmit` clean; `vitest run` -> **57 passed** (10 files); `npm run build` succeeded (single JS chunk ~712 kB).
- `scripts\test.ps1 -SkipFrontend` ran green; `scripts\dev.ps1` was parse-checked only.
- Dataset: regenerating `data/generate_dataset.py` reproduced `retail.db` and `dataset_summary.json` byte-for-byte; `foreign_key_check` empty, `integrity_check` ok. 500 customers, 12 stores, 100 products, 2,000 orders, 4,972 order items, 2,077 payments, 199 returns.
- Reference answers: `evaluation/verify_references.py` -> all 39 references verified (SQL and independent Python agree).
- Benchmark (demo_rules, rule-based planner, **not an LLM**): 35/41 (85.4%), holdout 9/16 (56.3%), security 71/72, execution success 100%, chart validity 100%, grounding 100%, follow-up accuracy 57.1%. Re-run reproduced these (latency differs).
- Server: the app served the built frontend and `/api/*` in demo mode (see `runtime_server.log`); in-process checks of health, ask, audit, session isolation, 400/413/429 behaved as designed.
- Demo script questions executed in demo mode with recorded outputs (docs/DEMO_SCRIPT.md).

## Known weaknesses (not hidden)
- The demo planner was iterated after benchmark failures (first run 27/41, then 35/41; holdout 8/16 then 9/16), so the benchmark score is optimistic.
- 6 benchmark failures: 3 real wrong results (Q09 limit, S2-T2, S2-T3), 3 right values in a rejected column shape (Q25, Q28, S1-T3). Details: docs/EVALUATION.md.
- Rate limiter/body cap/CORS have no automated tests. No authentication. No visual/accessibility QA recorded.
- `data/generate_dataset.py` mentions a non-existent `data/DATA_DICTIONARY.md`.

## Not done / manual steps remaining
1. **LLM key + live benchmark.** No LLM key exists here, so live mode has never run against a real model and no live accuracy exists. Add `LLM_*` to `.env`, run `evaluation\run_benchmark.py --mode live --holdout --security --delay 6`, document results separately.
2. **Deployment.** Not deployed. Docker is not installed on this machine, so the `Dockerfile` has not been built (paths were checked by reading the code). Build locally, then deploy with `render.yaml` on Render; verify `/api/health`.
3. **Demo video.** Not recorded; script ready in docs/DEMO_SCRIPT.md.
4. **Git / GitHub.** Not a git repository yet; initialise, commit (never `.env`), create a public GitHub repo.
5. Re-map REQUIREMENTS.md numbering to the real brief; candidate review checklist in docs/AI_DEVELOPMENT_LOG.md.

## Deliverable files
README.md, REQUIREMENTS.md, BUILD_STATUS.md, render.yaml, Dockerfile, scripts/dev.ps1, scripts/test.ps1, docs/{ARCHITECTURE,SECURITY,EVALUATION,TRADE_OFFS,DEMO_SCRIPT,AI_DEVELOPMENT_LOG,PROVIDERS,PRODUCT_RESEARCH}.md.

## Independent audit (2026-12-15) - findings and status
Safety held: every write/metadata/stacked/function/resource attack tried was blocked or bounded; `retail.db` hash unchanged.
Fixed after audit: totals/shares no longer shown for distinct-count columns (customers/orders); invalid `status` filter now 422 instead of 500; malformed Content-Length now 400; "deleted/erased/created/records/discount rate" phrases now return unsupported in demo mode; proxy headers enabled in the Docker CMD; MIT LICENSE added.
Still open (disclosed): demo planner can silently map an unfamiliar phrase to a nearby metric (the `resolved_question` line shows the mapping); some follow-ups inherit context surprisingly (e.g. "online orders" switches metric to order count); "verifications" are arithmetic-consistency checks over the same result, NOT proof the SQL answered the question; chunked bodies bypass the 16 KB Content-Length cap; session ids are client-chosen (not identities); react-router 6.x has 2 npm-audit advisories (client-only SPA); comparisons against periods outside 2025-01..2026-11 are not rejected.
