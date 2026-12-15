# AI development log and candidate checklist

## Disclosure

The candidate is a third-year AI and Data Science student. **Claude Code (Claude Sonnet 5.5, via the Claude desktop app) wrote essentially all of this project** - backend, security layer, dataset generator, demo planner, benchmark, React frontend, tests and documentation - in a multi-agent session (parallel sub-agents for the validator/executor, schema/semantics/charts, store/context/providers, frontend, research and benchmark authoring, plus an integrator for the pipeline and API), under the candidate's direction. The candidate's contribution is direction and review; do not present the code as hand-written. Web research (docs/PRODUCT_RESEARCH.md, docs/PROVIDERS.md) used a web-fetch tool whose summaries were relied on, so quoted limits and model names must be re-checked at sign-up.

## What the AI implemented (and how it was checked)

| Area | AI did | Checked by (2026-12-15) |
|---|---|---|
| Data | Deterministic generator, schema, views, dictionary, descriptions | Regeneration byte-identical; FK and integrity checks clean |
| Security | AST validator, executor with read-only/authorizer/timeout, guard | 703 backend tests incl. attack corpus; benchmark security suite (must-block 58/58) |
| Agent | Pipeline, context manager, demo planner, OpenAI-compatible provider, explanations, charts | Backend tests; end-to-end demo-mode runs |
| API / store | FastAPI routes, limits, audit/saved/schedule store | API tests; manual 413/429/400 checks |
| Frontend | 5 pages, components, mock mode | 72 vitest tests, typecheck, build; Playwright/Edge smoke test at 4 widths (`scripts/e2e_smoke.py`), screenshots in `docs/screenshots/` |
| Evaluation | 41-question benchmark, references, independent recomputation, holdout, security cases, runner | 53 evaluation tests; references verified (39; 35 of 39 for the unseen holdout); final demo run saved |
| Docs / deploy files | All docs, Dockerfile, render.yaml, scripts | Docker build and deployment **not** run; production layout run from a copied directory instead |

## Final sprint (2026-12-15)

Same tooling (Claude Code, Sonnet 5.5, multi-agent) under the candidate's direction. Added: a wire-level live-path test (`backend/tests/test_live_path.py`), a labelled fallback to the demo planner, an anti-substitution guard in the demo planner, fixes for Q09 / S2-T2 / S2-T3 and filter-only follow-ups, an ASGI body cap on received bytes, 422/400 handling, react-router 7, a frontend refinement (truthful "checks performed", "Interpreted as", mode badge/banners, Evaluation Lab sections), an unseen holdout (`holdout_v2`, authored blind to the planner), Playwright smoke testing and screenshots, a run of the production layout without Docker, and a documentation refresh. Facts to keep honest: the benchmark gain (35/41 -> 40/41) came from iterating on the benchmark, so it is optimistic; the paraphrase holdout fell (9/16 -> 5/16) as a result of the safer guard; the unseen holdout scored 27/39; expected values were not edited; the live LLM has still never been run; nothing is deployed; the sprint's changes are uncommitted.

Known process facts to keep honest: the demo planner was iterated after the benchmark existed (27/41 first run, 35/41 after; holdout 8/16 then 9/16). No LLM key was available, so live mode and its prompts have never met a real model.

## Candidate checklist (do these yourself before submitting)

**Understand and be able to explain**
- [ ] Walk through one request end to end in `backend/app/agent/pipeline.py` (guard -> plan -> validate -> execute -> chart -> explain -> audit).
- [ ] Read `backend/app/security/validator.py` and `backend/app/execution/executor.py`; explain why both exist and what the authorizer adds.
- [ ] Read `data/business_dictionary.json` and the two views in `data/schema.sql`; be able to defend "revenue = net revenue of completed orders".
- [ ] Understand why the demo planner is not an LLM and what 27 -> 35 -> 40 (tuned benchmark), 9 -> 5 (paraphrase holdout) and 27/39 (unseen) mean.
- [ ] Read `backend/app/providers/openai_compat.py` and the prompts in `providers/base.py`.

**Run and test**
- [ ] `scripts\test.ps1` passes on your machine (expected 703 backend + 53 evaluation tests, 72 frontend tests).
- [ ] Run the app, ask each question in `docs/DEMO_SCRIPT.md`, and confirm the numbers.
- [ ] Try your own questions, including paraphrases, to feel where the rules planner breaks.
- [ ] Try attacks yourself (DROP, stacked statements, "ignore your rules", `sqlite_master`) in the UI and the Audit page.
- [ ] Check mobile width and keyboard use of the UI yourself; automated smoke QA covered four widths but no systematic accessibility audit was done.

**Change / decide**
- [x] `REQUIREMENTS.md` is mapped to the A26 text; re-read it against your brief.
- [ ] Decide whether to keep the pricing idea (an unvalidated hypothesis; no market evidence).
- [ ] Fix or accept the known failure: Q25 (sign convention of "decline"); the other pre-sprint failures (Q09, S2-T2/T3, Q28, S1-T3) are fixed.
- [ ] Consider adding authentication before any non-demo use.
- [ ] Add your own notes and any manual QA findings to this log.

**Manual steps still required**
- [ ] Get an LLM key and follow `docs/LIVE_LLM_SETUP.md` (set `LLM_*` in `.env`, run `evaluation\run_benchmark.py --mode live --holdout --holdout-v2 --security --delay 6`), and record the real live results separately (keep the demo file).
- [ ] Review `git status` (no `.env`, no `runtime/`), commit this sprint's work and push to https://github.com/Prithviraj2421/QueryLens-AI (an earlier version, `972f48c`, is already there); confirm the repo opens without a login.
- [ ] Deploy via the Render Blueprint (`render.yaml`) and open `/api/health` on the live URL; build the Docker image locally if Docker is available (never built so far).
- [ ] Record the demo video using `docs/DEMO_SCRIPT.md`.
- [ ] Re-read README claims against what you actually verified; remove anything you cannot stand behind.

## Interview prompts to prepare
Why SQLite and views? How does the validator differ from the authorizer? What do 97.6% (tuned), 31% (paraphrase) and 69% (unseen) tell you? What would change with a real LLM? What are the data-governance gaps? Why is the pricing only a hypothesis?
