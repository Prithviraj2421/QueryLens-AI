# AI development log and candidate checklist

## Disclosure

The candidate is a third-year AI and Data Science student. **Claude Code (Claude Sonnet 5.5, via the Claude desktop app) wrote essentially all of this project** - backend, security layer, dataset generator, demo planner, benchmark, React frontend, tests and documentation - in a multi-agent session (parallel sub-agents for the validator/executor, schema/semantics/charts, store/context/providers, frontend, research and benchmark authoring, plus an integrator for the pipeline and API), under the candidate's direction. The candidate's contribution is direction and review; do not present the code as hand-written. Web research (docs/PRODUCT_RESEARCH.md, docs/PROVIDERS.md) used a web-fetch tool whose summaries were relied on, so quoted limits and model names must be re-checked at sign-up.

## What the AI implemented (and how it was checked)

| Area | AI did | Checked by (2026-12-15) |
|---|---|---|
| Data | Deterministic generator, schema, views, dictionary, descriptions | Regeneration byte-identical; FK and integrity checks clean |
| Security | AST validator, executor with read-only/authorizer/timeout, guard | 626 backend tests incl. attack corpus; benchmark security suite |
| Agent | Pipeline, context manager, demo planner, OpenAI-compatible provider, explanations, charts | Backend tests; end-to-end demo-mode runs |
| API / store | FastAPI routes, limits, audit/saved/schedule store | API tests; manual 413/429/400 checks |
| Frontend | 5 pages, components, mock mode | 57 vitest tests, typecheck, build; no systematic visual QA recorded in this log |
| Evaluation | 41-question benchmark, references, independent recomputation, holdout, security cases, runner | 21 comparator tests; references verified; demo run reproduced |
| Docs / deploy files | All docs, Dockerfile, render.yaml, scripts | Parse-checked; Docker build and deployment **not** run |

Known process facts to keep honest: the demo planner was iterated after the benchmark existed (27/41 first run, 35/41 after; holdout 8/16 then 9/16). No LLM key was available, so live mode and its prompts have never met a real model.

## Candidate checklist (do these yourself before submitting)

**Understand and be able to explain**
- [ ] Walk through one request end to end in `backend/app/agent/pipeline.py` (guard -> plan -> validate -> execute -> chart -> explain -> audit).
- [ ] Read `backend/app/security/validator.py` and `backend/app/execution/executor.py`; explain why both exist and what the authorizer adds.
- [ ] Read `data/business_dictionary.json` and the two views in `data/schema.sql`; be able to defend "revenue = net revenue of completed orders".
- [ ] Understand why the demo planner is not an LLM and what the 27 -> 35 and 8 -> 9 numbers mean.
- [ ] Read `backend/app/providers/openai_compat.py` and the prompts in `providers/base.py`.

**Run and test**
- [ ] `scripts\test.ps1` passes on your machine (expected 626 + 21 backend/eval tests, 57 frontend tests).
- [ ] Run the app, ask each question in `docs/DEMO_SCRIPT.md`, and confirm the numbers.
- [ ] Try your own questions, including paraphrases, to feel where the rules planner breaks.
- [ ] Try attacks yourself (DROP, stacked statements, "ignore your rules", `sqlite_master`) in the UI and the Audit page.
- [ ] Check mobile width and keyboard use of the UI; no systematic visual or accessibility QA was recorded.

**Change / decide**
- [ ] Re-map `REQUIREMENTS.md` to the real brief's numbering (it is provisional).
- [ ] Decide whether to keep the pricing idea (an unvalidated hypothesis; no market evidence).
- [ ] Fix or accept the known failures: Q09 default `LIMIT 10` on "list" questions, S2-T2/S2-T3 "best region" follow-ups, column-shape mismatches (Q25, Q28, S1-T3).
- [ ] Consider adding authentication before any non-demo use.
- [ ] Add your own notes and any manual QA findings to this log.

**Manual steps still required**
- [ ] Get an LLM key (see docs/PROVIDERS.md), set `LLM_*` in `.env`, run `evaluation\run_benchmark.py --mode live --holdout --security --delay 6`, and record the real live results separately (keep the demo file).
- [ ] `git init`, review `.gitignore` (no `.env`, no `runtime/`), commit, create a GitHub repo and make it public.
- [ ] Install Docker, build and run the image locally, then deploy via the Render Blueprint (`render.yaml`); open `/api/health` on the live URL.
- [ ] Record the demo video using `docs/DEMO_SCRIPT.md`.
- [ ] Re-read README claims against what you actually verified; remove anything you cannot stand behind.

## Interview prompts to prepare
Why SQLite and views? How does the validator differ from the authorizer? What does 85% vs 56% tell you? What would change with a real LLM? What are the data-governance gaps? Why is the pricing only a hypothesis?
