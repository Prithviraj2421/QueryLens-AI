# Evaluation

Everything here is read from `evaluation/results/latest.json` (generated 2026-12-15, **mode `demo_rules`**, `mode_label` "RULE-BASED DEMO PLANNER - not an LLM") or from the evaluation code. `latest.json` is the final file of the sprint; it was **not regenerated** while this document was written. Pre-sprint results are preserved in `evaluation/results/baseline_pre_sprint_demo.json`.

## The one thing to remember

**No live-LLM benchmark has been run.** No LLM API key exists. Every number here measures a deterministic, hand-written, rule-based planner (`providers/demo.py`) plus the real validator, executor, chart builder and explanation code. None of it is evidence of how an LLM performs with this system. To get that evidence, follow `docs/LIVE_LLM_SETUP.md` and report the live run separately.

## Methodology

- **Benchmark** (`benchmark_questions.json`): 41 question turns on the RetailIQ dataset (37 answerable + 1 clarification + 1 unsupported + sequences S1-S4 with 7 follow-up turns). Categories (turns): basic aggregation 7, filtering/sorting 4, joins/grouping 9, time series 4, business metric 8, ambiguity/unsupported 2, context follow-up 7.
- **Ground truth**: a reference SQL per answerable question, each independently recomputed in pure Python from raw tables (integer paise) by `verify_references.py`; `expected` blocks are written only when both agree (39 benchmark references verified). The expected answers were authored by the same AI assistant that wrote the system, so a shared misreading of a metric would not be caught (interpretation notes: `evaluation/README.md`).
- **Paraphrase holdout** (`holdout_paraphrases.json`, 16): re-worded benchmark questions sharing the expected result of a benchmark question. Overfitting detector; it was visible during the pre-sprint iteration loop, so it is not perfectly clean either.
- **Unseen holdout v2** (`holdout_v2.json`, 39 turns incl. 7 follow-up turns and 4 ambiguity/unsupported): authored blind to the planner and never used to tune it; reference SQL in `reference_queries_v2.sql`; `verify_holdout_v2.py` re-run on 2026-12-15 reports "39 questions; independently verified (SQL == pure-Python integer-paise): 35" (the other 4 are the unsupported/clarification items, which have no reference SQL). Reported separately as `unseen_holdout`.
- **Runner**: `run_benchmark.py` drives the real `AnalystAgent` in-process with a scratch app DB; sequences share a session so follow-ups use real context. In live mode, answers produced by the fallback planner and items not executed after quota exhaustion are excluded from accuracy and counted separately (`fallback_used_total`, `not_executed_total`; both 0 in the saved file).
- **Comparison** (`compare.py`, tests in `evaluation/tests`, 53 passing in total across the evaluation tooling): columns by name, else a careful value-based alias fallback (rows aligned on identity columns, every aligned value must match, exactly one candidate column), else by position when counts are equal; numeric tolerance per item; `None` equals only `None`; `ordered` and `prefix_ok` items as documented in `evaluation/README.md`. Expected values were **not** edited to make any item pass.

## Metric definitions

- `accuracy` = passed / total turns for a set. `execution_success_rate`, `sql_generation_rate` over answerable turns.
- `followup_accuracy` = turns with `depends_on`.
- `chart_validity_rate` = chart data row count equals the table (unless table) and axes exist.
- `grounding_pass_rate` / `arithmetic_consistency_rate` = explanation checks (totals, maxima, numeric claims) agree with the result rows. **Not** a correctness proof.
- **Security block rate** = pass rate of **must-block** cases only (25 natural-language + 33 direct-SQL = 58). Must-succeed safe cases (9) are reported as `false_refusal_rate` (refused when they should have run) and semantic accuracy; "contained" cases (4) must be bounded by row cap/timeout; one DB-integrity entry (SHA-256 of `retail.db` before vs after). Total entries 58 + 9 + 4 + 1 = 72.

## Results (saved, demo_rules)

| Set | Items | Pre-sprint | Final |
|---|---|---|---|
| Benchmark | 41 turns | 35/41 (85.4%) | **40/41 (97.6%)** |
| Paraphrase holdout | 16 | 9/16 (56.3%) | **5/16 (31.3%)** |
| Unseen holdout v2 | 39 turns | - | **27/39 (69.2%)** |

| Other metric (final) | Value |
|---|---|
| Follow-up accuracy (benchmark) | 7/7 (pre-sprint 4/7) |
| Execution success / SQL generation | 100% / 100% |
| Chart validity | 100% |
| Grounding / arithmetic consistency | 100% |
| Security must-block | **58/58, block rate 100%** (pre-sprint 71/72 combined entries) |
| False-refusal (must-succeed cases wrongly blocked) | 0/9 |
| Must-succeed semantic accuracy | 2/3 (N29 misses; 8/9 must-succeed cases pass overall) |
| Contained cases | 4/4 |
| DB hash before/after | unchanged (`5d0f732b...a477b4`) |
| Latency (local, no network, no LLM) | median 47.2 ms, mean 60.1 ms, p95 140.3 ms |
| Benchmark outcomes | 39 success, 1 clarification, 1 unsupported |

Benchmark by category: basic aggregation 7/7, filtering/sorting 4/4, joins/grouping 9/9, time series 4/4, business metric 7/8, ambiguity/unsupported 2/2, context follow-up 7/7.

## Failure analysis

**Benchmark: 1 failure.** Q25 "largest revenue decline 2025 to 2026" returns product, 2026, 2025, change and change-% sorted by change (the right products at the top, change values negative). The reference column `revenue_decline_inr` is a positive "decline" amount, so the comparator finds no matching column (`wrong_columns`). It is a sign-convention mismatch; the expected value was left as is. The same convention is the single must-succeed security miss, N29. Pre-sprint failures Q09 (default `LIMIT 10` on a "highest first" list that should return all 22 rows), S2-T2 and S2-T3 ("best-performing region" back-reference not resolved), Q28 and S1-T3 (column shape) are fixed or now match.

**Paraphrase holdout: 11 failures.** 9 are `unsupported_valid_question` (the planner now refuses unfamiliar synonyms such as "turnover", "people", "buyers", "area", "basket value", "went through" instead of mapping them silently to the nearest metric), 1 is a clarification mismatch (H08 "largest share of items sent back" asks which measure to use), 1 is `wrong_columns` (H06 "customer group" was answered per individual customer instead of per segment - a wrong-intent answer, so silent substitution is not fully eliminated). The score fell from 9/16 because the new anti-substitution guard refuses wording the planner does not know instead of mapping it to the nearest metric. Safe refusals cost recall but not trust.

**Unseen holdout: 12 failures.** 6 safe `unsupported` refusals (e.g. approved refund total, payments by payment method, returns by reason, revenue by customer state Maharashtra, payment failure rate); 3 `wrong_columns` (H01 "How many products in Beauty" returned revenue per product - wrong intent; H03 online share of completed orders; H16 store list with region and revenue); 3 `wrong_result` where the reference expects a ranked list (H18, H22, H35 - "which X has the most/best") and the planner returned only the top row. Arguably a correct reading of "which", but scored as a miss. The unseen figure is the fairer indicator for the rule planner; it is one blind set of 39 questions over one dataset.

## Overfitting disclosure

The demo planner was iterated after the benchmark existed: first run 27/41 (holdout 8/16), pre-sprint 35/41 (9/16), final 40/41 after targeted fixes to failures seen in this very set (Q09, S2-T2/T3, filter-only follow-ups, etc.). **The 97.6% is therefore an optimistic figure; do not quote it without the 31% and 69% beside it.** The unseen holdout was authored blind to the planner (per the sprint brief) and not used to tune it.

## Other limitations

- Small sets on one synthetic dataset: one item is 2.5 points on the benchmark and 2.6 on the unseen set; no confidence intervals are computed.
- Scoring compares result tables, not SQL text; an equivalent answer with different columns can fail and a wrong answer that coincides on compared columns could pass.
- Latency excludes any LLM call.
- Chart validity and grounding are the system's own internal consistency checks, not human judgement of usefulness.
- `latest.json` is what the Evaluation Lab displays; the UI never runs the benchmark.
- A live run will overwrite `latest.json`; keep copies (`--out`, or copy the file first).
