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
| `compare.py` | `compare_results(expected, columns, rows) -> (ok, message)` (tests: `tests/test_compare.py`) |
| `run_benchmark.py` | In-process runner producing `results/latest.json` (the file `/api/evaluation` serves) |

## Commands (from the repo root, backend venv)
```
backend/.venv/Scripts/python evaluation/verify_references.py --write   # build/verify expected results
cd backend && .venv/Scripts/python -m pytest ../evaluation/tests/test_compare.py -q
backend/.venv/Scripts/python evaluation/run_benchmark.py --mode auto --holdout --security
backend/.venv/Scripts/python evaluation/run_benchmark.py --stub --stub-faults      # runner self-test only
```
Modes: `auto` = live LLM if `LLM_*` env vars are set, else demo rules; `live` = require the LLM (runner error otherwise);
`demo` = rule-based planner. The recorded `mode` is what the agent reports. Demo results are saved with
`mode: "demo_rules"` and the console prints `DEMO RULES MODE - not an LLM accuracy result`.
`--stub` uses a fake agent that answers from the reference SQL: it validates the runner logic only, always writes to a temp file
(never `latest.json`) and is not a result of any QueryLens component. The runner uses a scratch `app.db`, never `runtime/app.db`.
Options: `--delay` (seconds between LLM calls), `--ask-timeout`, `--only Q01 S1-T1`.
Exit code is non-zero only for runner errors, not for failed tests.

## Scoring rules
* Each turn gets its own question text; a sequence (`S1`..`S4`) shares one session so follow-ups use real context. Every
  follow-up is still scored on its own result table.
* Result comparison: columns by name (case-insensitive), else by position if the column count is equal; extra actual columns are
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
