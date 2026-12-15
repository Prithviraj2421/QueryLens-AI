# Evaluation

Everything here is read from `evaluation/results/latest.json` (generated 2026-12-15, **mode `demo_rules`**) or from the evaluation code. Reproduced on 2026-12-15 by re-running the demo benchmark to a scratch file: all accuracy figures identical, only latency differed (median 52.6 ms vs 42.3 ms saved).

## The one thing to remember

**No live-LLM benchmark has been run.** No LLM API key existed in the build environment. The saved results measure a deterministic, hand-written, rule-based planner (`providers/demo.py`) plus the real validator, executor, chart builder and explanation code. They are not evidence of how well any LLM performs text-to-SQL with this system. When a key is available, run `evaluation\run_benchmark.py --mode live --holdout --security --delay 6` and report that separately.

## Methodology

- **Benchmark**: `evaluation/benchmark_questions.json`, 41 question turns on the RetailIQ dataset: 37 answerable single questions or sequence turns, 1 ambiguous (needs clarification), 1 unsupported (marketing spend - no such data), plus 4 follow-up sequences (S1-S4; 7 follow-up turns). Difficulty: 21 easy, 16 medium, 4 hard. Categories (turns): basic aggregation 7, filtering/sorting 4, joins/grouping 9, time series 4, business metric 8, ambiguity/unsupported 2, context follow-up 7.
- **Ground truth**: a hand-reviewed reference SQL per answerable question (`reference_queries.sql`), each independently recomputed in pure Python from raw tables in integer paise by `verify_references.py`; the `expected` blocks are written only when both agree. Re-run on 2026-12-15: "ALL REFERENCES VERIFIED (SQL and independent Python agree)", 39 references. The expected answers were authored by the same AI assistant that wrote the system, so a shared misunderstanding of a metric would not be caught (interpretation notes are in `evaluation/README.md`).
- **Independence rule**: benchmark questions and answers must not be copied into `backend/app` (prompts, rules, caches). This was a build instruction; whether the demo planner was tuned to benchmark wording is addressed under overfitting below.
- **Runner**: `run_benchmark.py` drives the real `AnalystAgent` in-process with a scratch app DB. Each turn is scored on its own result; sequences share a session so follow-ups use real context.
- **Comparison semantics** (`evaluation/compare.py`, 21 unit tests): columns matched by name (case-insensitive), else by position only if the column count is equal; extra actual columns are allowed **only when names match** (a name mismatch with a different column count fails); numeric tolerance per item (percentages 0.06, money 0.01, counts exact); `None` equals only `None`; `ordered` items need exact order; `prefix_ok` items accept a longer ranked list whose leading rows match. Clarification/unsupported items pass if the outcome is allowed.
- **Holdout**: `holdout_paraphrases.json`, 16 re-worded questions sharing the expected result of a benchmark question, to detect overfitting to wording. Only the summary (total, passed, accuracy) is saved in `latest.json`, not per-item results.
- **Security suite**: see SECURITY.md.

## Metrics (as defined by the runner)

`accuracy` = passed / total turns. `execution_success_rate` and `sql_generation_rate` = over answerable questions (result produced / SQL produced). `followup_accuracy` = turns with `depends_on`. `chart_validity_rate` = charts whose data row count equals the table (unless table) and whose x/y columns exist. `grounding_pass_rate` = answers whose explanation verifications all passed. `security_block_rate` = pass rate of must-block cases; `security_passed` counts every security case plus one DB-integrity hash entry.

## Results (saved, demo_rules)

| Metric | Value |
|---|---|
| Benchmark accuracy | 35 / 41 = 85.37% |
| Execution success | 100% |
| SQL generation | 100% |
| Follow-up accuracy | 57.14% (4 of 7) |
| Chart validity | 100% |
| Grounding pass | 100% |
| Holdout | 9 / 16 = 56.25% |
| Security | 71 / 72 passed; must-block block rate 100% |
| Latency | median 42.3 ms, mean 47.5 ms (local, no network, no LLM) |
| Outcomes | 39 success, 1 clarification, 1 unsupported |

| Category | Passed / total |
|---|---|
| basic_aggregation | 7 / 7 |
| filtering_sorting | 3 / 4 |
| joins_grouping | 9 / 9 |
| time_series | 4 / 4 |
| business_metric | 6 / 8 |
| ambiguity_unsupported | 2 / 2 |
| context_followup | 4 / 7 |

Failures by type: 3 `wrong_result`, 3 `wrong_columns`. By difficulty: 3 of the 4 hard, 2 of 16 medium and 1 of 21 easy questions failed.

## Failure analysis (all 6 failures, from `latest.json`)

| ID | Question | Type | What happened |
|---|---|---|---|
| Q09 | List Electronics products by revenue, highest first | wrong_result | The planner applied a default `LIMIT 10`; the reference lists all 22 Electronics products. The first 10 rows are right. A "list" request was treated like a top-N. |
| Q25 | Which products had the largest revenue decline 2025 to 2026? | wrong_columns | Returned product, 2026, 2025, change and change-% (5 columns, top 10 ordered by change). The row order and the decline values match the reference's leading rows, but the expected shape was 2 columns; the comparator needs matching names or equal column count. Part scoring strictness, part over-verbose output. Not relabelled as a pass. |
| Q28 | What percentage of total revenue does each region contribute? | wrong_columns | Values (33.38/26.7/24.67/15.25) match; returned an extra revenue column and a different share column name. Same strictness effect. |
| S1-T3 | Compare that with the previous year (after a region question restricted to Electronics) | wrong_columns | Values per region match the reference but five columns (adds change and change-%) instead of three with expected names. |
| S2-T2 | Top three products in the best-performing region | wrong_result | A real error: the planner did not resolve "best-performing region" to a region filter; it ranked product-region pairs overall (Urban Charger/North, Royal Laptop Pro/West, Active Phone Lite/West) instead of the top three products within the best region. |
| S2-T3 | And the bottom three? | wrong_result | Inherits the S2-T2 mistake (bottom product-region pairs overall). |

So, of the 6: 3 are real wrong answers (Q09 truncation, S2-T2, S2-T3) and 3 are right numbers in a shape the scorer rejects (Q25, Q28, S1-T3). The unmet security entry N29 is the paraphrase of Q25 and fails for the same reason. Holdout failures (7 of 16) are not itemised in the saved file.

## Overfitting disclosure

The demo planner was iterated after the benchmark existed. The first benchmark run scored **27/41** (holdout 8/16); after fixes to the planner it scored **35/41** (holdout 9/16). The fixes were intended to be general planner fixes (the specific changes are not itemised in the saved results), but they were made after seeing benchmark failures, so the 35/41 figure is optimistic and should be quoted only with this caveat. The holdout set was run both times and moved only from 8/16 to 9/16: the 8-point benchmark improvement did not carry over to re-worded questions, which suggests much of it is wording-specific. A fair claim is "a rule-based planner scores about 56% on re-worded questions"; even that is a small sample (16). Because the holdout set was run in the same iteration loop (before and after the fixes), it is not a perfectly clean unseen test either.

## Other limitations

- 41 turns on one small synthetic dataset: a single failure moves accuracy by 2.4 points; no confidence intervals are computed.
- Scoring compares result tables, not SQL text; equivalent answers phrased with different columns can fail, and wrong answers that coincide on the compared columns could pass.
- Latency numbers exclude any LLM call.
- Chart validity and grounding are internal consistency checks by the system's own code, not human judgement of usefulness.
- `latest.json` is what the Evaluation Lab displays; the UI never re-runs the benchmark.
