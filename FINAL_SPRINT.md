# FINAL_SPRINT - prioritised checklist (2026-12-15), final statuses

Status key: [x] done+verified, [~] partly, [ ] todo, [B] blocked on user/credentials.

## Inspection findings (code vs docs vs reported results)
- No LLM key exists here -> the live LLM has never run against a real model. [B]
- Saved benchmark = demo_rules (rule-based planner). Pre-sprint baseline: `evaluation/results/baseline_pre_sprint_demo.json` (35/41, holdout 9/16, security 71/72).
- The one "security" miss (N29) was a *semantic* must-succeed case counted in the security total -> now separated (must-block 58/58; false-refusal 0/9; semantic reported apart).

## P0 - real LLM path
- [x] Adapter reviewed: OpenAI-compatible `/chat/completions`, JSON mode, env-only config.
- [x] Prompt contains question, schema, approved relations, metric definitions, context, data window, restrictions; no benchmark data (test).
- [x] Live-path test against a real local HTTP server speaking the OpenAI wire format, incl. hostile SQL from the "LLM" blocked (`backend/tests/test_live_path.py`).
- [x] Labelled fallback when the LLM quota/network fails (`meta.fallback_note`, `FALLBACK_TO_DEMO`).
- [B] Run a real LLM end-to-end + benchmark + holdouts (needs a free-tier key). Steps: `docs/LIVE_LLM_SETUP.md`.

## P0 - correctness
- [x] Q09, S2-T2, S2-T3 root-caused and fixed generally (benchmark now 40/41).
- [x] Silent substitution eliminated -> unsupported/clarify (paraphrase holdout dropped to 5/16 as a consequence; disclosed).
- [x] Filter-only follow-ups keep metric/grouping; "drop the filter"; context unchanged after failed turns.
- [x] Comparator alias matching with negative tests; separate security / semantic / false-refusal metrics.
- [x] New unseen holdout (`holdout_v2`, 39 questions, 35 independently verified): 27/39.
- [~] Q25 still fails (sign convention); expected values deliberately not edited.

## P0 - security
- [x] ASGI body cap on received bytes; 422 for invalid audit status; 400 for bad Content-Length.
- [x] Adversarial suite with DB hash before/after: must-block 58/58, hash unchanged.
- [x] npm advisories: react-router-dom 7.18.7, `npm audit --omit=dev` 0. [~] Dev-only advisories remain (vite5/vitest2/esbuild), not shipped.

## P1 - product
- [x] Frontend refinement + browser QA at 1440/1280/768/390 (43-44 checks each, no overflow/console errors).
- [x] README screenshots (Playwright + Edge) in `docs/screenshots/`.
- [x] Production-like run without Docker (built frontend, `PORT`, writable `app.db`): health, SPA, 404, `app.db` creation verified. Docker image itself never built.

## P1 - release
- [x] REQUIREMENTS.md re-mapped to the real A26 text; README, SECURITY, EVALUATION, TRADE_OFFS, DEMO_SCRIPT, ARCHITECTURE refreshed; docs/LIVE_LLM_SETUP.md added.
- [x] Full test rerun (backend 703, evaluation 53, frontend 72); benchmark results are the final `latest.json` (not re-run during documentation).
- [ ] Secrets scan and clean commit: **not done by this documentation pass**; candidate to run `git status` and review before committing. No push without authorisation.
- [x] FINAL_RELEASE_REPORT.md with go/no-go.

## Still required from the candidate
- [ ] Obtain an LLM key and run the live benchmark. [ ] Commit and push. [ ] Deploy (Render). [ ] Record the 3-minute video. [ ] Confirm the repo and demo links open without access requests.
