# BUILD_STATUS

Last updated: 2026-12-15 (end of final sprint). Only facts that were executed or read in code are listed. Narrative and go/no-go: FINAL_RELEASE_REPORT.md.

## Verified results (run 2026-12-15)
- Backend: `cd backend; python -m pytest -q` -> **703 passed**, 1 deprecation warning (starlette/httpx TestClient). Evaluation tooling: `python -m pytest ../evaluation/tests -q` -> **53 passed**.
- Frontend (`$env:Path += ';C:\Program Files\nodejs'`): `npm test` -> **72 passed** (13 files); `npm run typecheck` clean; `npm run build` ok (single JS chunk 747 kB, 214 kB gzip); `npm audit --omit=dev` -> **0 vulnerabilities** (react-router-dom 7.18.7). Dev-only advisories (vite 5 / vitest 2 / esbuild) remain and are not shipped.
- Benchmark (`evaluation/results/latest.json`, mode `demo_rules`, rule-based planner, **not an LLM**; not re-run while documenting): benchmark 40/41 (97.6%), follow-up 7/7, paraphrase holdout 5/16 (31.3%), unseen holdout 27/39 (69.2%), security must-block 58/58, false-refusal 0/9, DB hash unchanged. Pre-sprint baseline kept in `evaluation/results/baseline_pre_sprint_demo.json` (35/41, holdout 9/16, security 71/72).
- `evaluation/verify_holdout_v2.py` re-run: 39 questions, 35 independently verified (SQL equals pure-Python recomputation).
- Live path: `backend/tests/test_live_path.py` (real local HTTP server, OpenAI wire format; hostile SQL blocked; malformed output; 429 fallback). **No real LLM was ever called.**
- Production layout without Docker: `backend/app` + `data` + `evaluation/results` + `frontend/dist` copied to a scratch directory, `PORT` set, uvicorn started from the backend dir, writable `runtime/app.db`: `/api/health` ok, `/` served the SPA, `/api/nope` returned 404, `app.db` was created. (Reported by the sprint run; not repeated while writing docs.)
- Browser QA: `scripts/e2e_smoke.py` (Playwright + installed Edge) against that server at 1440/1280/768/390: 43-44 checks per width, no horizontal overflow, no console errors or failed API calls, chart + table render, follow-up and refusal flows, audit lists the requests. Screenshots in `docs/screenshots/`.
- Demo script questions were re-run in-process in demo mode and their outputs recorded in `docs/DEMO_SCRIPT.md`.

## Known weaknesses (not hidden)
- Benchmark 97.6% is optimistic (planner iterated on it). Paraphrase holdout fell from 9/16 to 5/16 because unfamiliar synonyms are now refused instead of silently substituted. Unseen 69.2% is the fairer rule-planner figure.
- Q25 fails (sign convention of "decline"); expected values were not edited to hide it.
- Follow-up context inheritance can still surprise. "Verifications" are arithmetic-consistency checks, not proof of correctness.
- Rate limiter and concurrency cap have no automated test. No authentication; session ids are client-chosen.
- `.env.example` does not list `FALLBACK_TO_DEMO` (documented in README).
- `render.yaml` sets `LLM_MODEL=gemini-3.5-flash-lite` from research that was not independently re-verified; copy the current model name at sign-up.
- `data/generate_dataset.py` mentions a non-existent `data/DATA_DICTIONARY.md`.

## Not done / manual steps remaining
1. **LLM key + live run.** Blocked: needs credential. Steps in docs/LIVE_LLM_SETUP.md.
2. **Deployment.** Not deployed; Docker image never built.
3. **Demo video.** Not recorded.
4. **Commit and push.** This sprint's work is uncommitted/unpushed (earlier push: `972f48c` to https://github.com/Prithviraj2421/QueryLens-AI).
5. Candidate review checklist in docs/AI_DEVELOPMENT_LOG.md.

## Audit history
2026-12-15 independent audit: safety held (`retail.db` hash unchanged). Items it raised and their sprint status: silent substitution (fixed: refuse/clarify), filter-only follow-up switching metric (fixed), chunked-body cap bypass (fixed: ASGI middleware), 500 on bad status / Content-Length (fixed: 422 / 400), react-router advisories (fixed: v7), invalid-period comparisons (previous-year outside the data window now refused), REQUIREMENTS numbering (re-mapped to A26), non-additive totals for distinct counts (fixed). Still open: see above.
