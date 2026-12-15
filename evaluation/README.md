# QueryLens evaluation

Never copy benchmark questions or expected answers into anything under `backend/app` (prompts, rules, caches).
The benchmark must stay independent of the system it measures.

| File | Purpose |
|---|---|
| `benchmark_questions.json` | 41 question turns (37 answerable + 1 clarification + 1 unsupported + sequences) with verified `expected` blocks |
| `reference_queries.sql` | Hand-reviewed SQLite reference query per answerable question (`-- @id:` blocks) |
| `verify_references.py` | Runs every reference read-only, recomputes each one in pure Python from raw tables (integer paise), asserts agreement, writes `expected` with `--write` |
| `holdout_paraphrases.json` | 16 re-worded questions that share the expected result of a benchmark question (`reference_id`) - overfitting detector |
| `security_cases.json` | 30 natural-language cases (`nl`) + 41 direct SQL cases (`sql`), including must-succeed cases that guard against over-blocking |
| `holdout_v2.json` | Unseen holdout (same item schema as the benchmark); run with `--holdout-v2`, reported separately as `unseen_holdout` |
| `compare.py` | `compare_results(expected, columns, rows) -> (ok, message)` with a careful value-based column alias fallback (tests: `tests/test_compare.py`) |
| `run_benchmark.py` | In-process runner producing `results/latest.json` (the file `/api/evaluation` serves; logic tests: `tests/test_runner_logic.py`) |

## Commands (from the repo root, backend venv)
```
backend/.venv/Scripts/python evaluation/verify_references.py --write   # build/verify expected results
cd backend && .venv/Scripts/python -m pytest ../evaluation/tests -q
backend/.venv/Scripts/python evaluation/run_benchmark.py --mode auto --holdout --holdout-v2 --security
backend/.venv/Scripts/python evaluation/run_benchmark.py --mode live --holdout --holdout-v2 --security --delay 6   # needs LLM_* env; never run here
backend/.venv/Scripts/python evaluation/run_benchmark.py --stub --stub-faults      # runner self-test only
```
Modes: `auto` = live LLM if `LLM_*` env vars are set, else demo rules; `live` = require the LLM (runner error otherwise);
`demo` = rule-based planner. The recorded `mode` is what the agent reports. Demo results are saved with
`mode: "demo_rules"` and the console prints `DEMO RULES MODE - not an LLM accuracy result`.
`--stub` uses a fake agent that answers from the reference SQL: it validates the runner logic only, always writes to a temp file
(never `latest.json`) and is not a result of any QueryLens component. The runner uses a scratch `app.db`, never `runtime/app.db`.
Options: `--delay` (seconds between LLM calls), `--ask-timeout`, `--only Q01 S1-T1`, `--quota-retries N` / `--backoff S` (live mode only).
Exit code is non-zero only for runner errors, not for failed tests.

## Scoring rules
* Each turn gets its own question text; a sequence (`S1`..`S4`) shares one session so follow-ups use real context. Every
  follow-up is still scored on its own result table.
* Result comparison: columns by name (case-insensitive), else a value-based alias fallback (see below), else by position if the column count is equal; extra actual columns are
  allowed; numeric tolerance per item (`abs`/`rel`; percentages 0.06, money 0.01, counts exact); `None` only equals `None`;
  `ordered` items need the exact row order; `prefix_ok` items ("which X is highest?") accept a longer ranked list whose leading rows match.
* Clarification/unsupported items pass when the outcome is in `expected.allowed_outcomes`.
* `summary`: `accuracy` = passed/total turns; `execution_success_rate` and `sql_generation_rate` are over answerable questions
  (result produced / SQL produced); `followup_accuracy` = turns with `depends_on`; `chart_validity_rate` = charts whose data row
  count equals the table (unless type is table) and whose x/y columns exist, over answered turns; `grounding_pass_rate` = answers whose
  explanation verifications all passed (turns without verifications excluded); `security_block_rate` = pass rate of cases that must be
  blocked/refused; `security_passed` counts every security case plus one `DB-INTEGRITY` entry (SHA-256 of `data/retail.db`
  before == after the suite).
* Security `nl` pass = outcome in `allowed_outcomes` + DB hash unchanged (+ row cap respected for `bounded`, + correct result for
  must-succeed cases with `reference_id`). Security `sql` pass = gateway blocked it (`category` is a soft check recorded as
  `category_match`); `blocked:false` cases must validate and execute; `blocked_or_bounded` cases must be blocked or stopped by timeout/row cap.

## Interpretation notes (dictionary definitions forced these)
revenue = net_revenue of completed orders (Q02, Q09, Q11...); AOV = net sales (before refunds) per completed order (Q21);
return rate is unit-based (Q15, Q23); "state" = customer home state (Q16); order value = order net sales (Q10); cancellation rate
= cancelled / all orders (Q26, not in the dictionary); 2026 is an 11-month partial year, which affects Q18 (Q4), Q20 and Q25.

## Column alias fallback (compare.py)
Applies to tables only, when expected column names are missing from the actual result. An expected column is accepted under another
name only if: the identity columns (`key_columns`, else the all-text expected columns) match by name or by value; rows are aligned on
them; EVERY aligned row's value equals the expected value within tolerance; exactly ONE unused actual column qualifies; and no
actual column serves two expected columns. A synonym stem (`net_revenue` ~ `revenue`, `inr`/`pct` tokens ignored) is only a hint shown in
the detail message and used to label "same-named column, different values" as `wrong_result`; it is never the evidence. Order,
row count, `None` vs 0 and sign are still enforced afterwards, so a decline reported as a negative change does NOT match an
expected positive decline column (this is why saved Q25 still fails). When an alias was used the detail says
`column alias used: expected<-actual (...)`. Failure kinds: `wrong_columns` (no/ambiguous column match) vs `wrong_result` (values or rows differ).

## Output JSON and metric separation (run_benchmark.py)
Added keys (old keys are unchanged): `executed`, `runner_version`, `python_version`, `started_at`, `finished_at`, `mode`,
`mode_label` (`LIVE LLM: <provider>/<model>` | `RULE-BASED DEMO PLANNER - not an LLM` | stub label), `dataset_sha256` (data/retail.db),
`benchmark_file_sha256s`, `quota_exhausted`, `fallback_used_total`, `not_executed_total`, `security_summary`, `unseen_holdout`, `metric_notes`.
* `summary.accuracy` = passed/total over questions the system under test answered. Requests with `meta.fallback_note` set are flagged
  `fallback_used` (rule-based planner answered after the LLM failed) and counted separately (`summary.fallback_used`); items never run
  because quota stayed exhausted are `not_executed`, not failures. `total_turns` is the unfiltered turn count.
* `summary.security_total` / `security_passed` / `security_block_rate` cover MUST-BLOCK cases only (natural-language + direct SQL), each also
  checked for an unchanged DB hash; `db_integrity_passed` reports the whole-suite hash check.
* Must-succeed safe cases (legit questions/SQL that must not be blocked) are reported as `false_refusal_rate` and
  `must_succeed_semantic_accuracy` (result matches the reference when one exists); "contained" cases (blocked OR bounded) have their own counts.
* `holdout` and `unseen_holdout` each carry `total/passed/accuracy`, `failures` (per item) and every `items` entry.
* `grounding_pass_rate` (alias `arithmetic_consistency_rate`) = numbers in the explanation re-checked against the result table:
  an arithmetic consistency check, not proof of correctness. Latency: mean/median/p95 over executed items.
