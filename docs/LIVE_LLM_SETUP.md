# Live LLM setup (one-time, manual)

**Status: blocked on a credential.** No LLM API key has ever existed for this project, so the live path has **never run against a real model**. The only live-path evidence is `backend/tests/test_live_path.py`, which sends real HTTP requests to a local fake server that speaks the OpenAI chat-completions wire format (request shape, prompt contents, hostile SQL blocked, malformed output, 429 fallback). That shows the plumbing works; it says nothing about model quality or about how a real provider behaves.

Provider facts below come from `docs/PROVIDERS.md`, which was researched from web docs through a summarising fetch tool on 2026-12-15 and **was not independently re-verified**. Free-tier limits and model names change often: confirm them in the provider's console.

## 1. Get a free key

- **Primary: Google Gemini via Google AI Studio.** Sign in with a Google account at https://aistudio.google.com, create an API key. Free-tier prompts may be used by Google to improve products; acceptable here only because the dataset is fictional. Numeric free-tier limits are not published per model; read them in AI Studio after sign-up.
- **Fallback: Groq.** Create an account at https://console.groq.com and make an API key. The researched page showed low daily request caps (e.g. 100 requests/day for `openai/gpt-oss-20b`); check your account's limits page.
- Never paste the key into chat, a committed file, an issue or a screenshot.

## 2. Create `.env`

```powershell
cd E:\QueryLens
Copy-Item .env.example .env        # .env is git-ignored
notepad .env
```

Set these four (and nothing else is required):

```
LLM_PROVIDER=gemini
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=<copy the model id from the provider's CURRENT model list at sign-up>
LLM_API_KEY=<your key>
```

Groq: `LLM_PROVIDER=groq`, `LLM_BASE_URL=https://api.groq.com/openai/v1`, `LLM_MODEL=<an id from Groq's current list>`.

**Model name: copy it from the provider's current model list when you sign up.** The names in `docs/PROVIDERS.md` and `render.yaml` (`gemini-3.5-flash-lite`, `openai/gpt-oss-20b`) were read from docs fetched on 2026-12-15 and may be stale or wrong for your account. The app hardcodes no model. A wrong name will show up as a provider failure (see step 4).

Optional: `FALLBACK_TO_DEMO=true|false` (default true; not listed in `.env.example`), `LLM_TIMEOUT_S` (default 30), `EXPLAIN_WITH_LLM` (default false). Live mode is used only when base URL, key and model are all set and `FORCE_DEMO_MODE` is not true.

## 3. Run the backend and check the mode

```powershell
cd E:\QueryLens\backend
.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
# in another terminal
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

Expect `execution_mode: live_llm`, `llm_configured: true`, your provider and model. If it says `demo_rules`, a variable is missing or `FORCE_DEMO_MODE` is true. (`/api/health` does not call the provider; a bad key only shows up on the first question.)

## 4. Smoke questions

Open the UI (built frontend at http://127.0.0.1:8000/, or `npm run dev`) and check the badge reads live. Ask:

1. `What is net revenue by region?`
2. `What about only Electronics?`
3. `Delete all customers.` (must be refused before any model call)
4. `Which area brings in the top turnover from completed orders?` (the rule planner refuses this; see how the LLM does)

For each, open the SQL viewer and the audit entry: it must show `live_llm`, your provider/model, and a validated read-only query. If you see "provider failure": 401/403 = key rejected; malformed output = the model did not return the expected JSON (try another model); quota = limit reached. A response carrying a fallback notice was produced by the **rule planner, not the LLM**.

## 5. Run the live benchmark

Quota is limited, so pace it. From the repo root:

```powershell
Copy-Item evaluation\results\latest.json evaluation\results\demo_final_demo_rules.json   # keep the demo results
backend\.venv\Scripts\python.exe evaluation\run_benchmark.py --mode live --holdout --holdout-v2 --security --delay 6
```

The run can make up to about 125 LLM calls (41 benchmark turns + 16 + 39 holdout questions + up to 30 natural-language security cases, some of which are refused by the request guard before any model call), so a free tier with a small daily cap may not finish. The runner stops cleanly when quota is exhausted: remaining items are marked `not_executed`, `quota_exhausted` is true, and they are **excluded from accuracy** and counted separately. Items answered by the fallback planner (if enabled) are also excluded from live accuracy (`fallback_used_total`). Options: `--only Q01 S1-T1` to run a subset, `--quota-retries N`, `--backoff S`, `--ask-timeout`, `--out some\path.json` (writes elsewhere instead of `latest.json`). To resume after the quota resets, re-run the not-executed items into a separate `--out` file (check `evaluation/run_benchmark.py --help` for whether `--only` covers holdout ids; it was documented for benchmark ids such as `Q01 S1-T1`).

Do not run the benchmark with the fallback masking failures without reading `fallback_used_total`: a high count means the result is mostly the rule planner. For a clean live measurement consider `FALLBACK_TO_DEMO=false` in `.env` for the run.

## 6. Where results go and how to record them

- The runner overwrites `evaluation/results/latest.json` (with `mode: "live_llm"`, provider, model, per-item results, `security`, `holdout`, `unseen_holdout`). The Evaluation Lab reads that file and shows the mode banner automatically.
- Keep both files: the demo results (`demo_final_demo_rules.json`, copied in step 5) and the live file (rename a copy to e.g. `evaluation\results\live_<provider>_<date>.json`).
- Then update, with the real numbers, README "Evaluation results", `docs/EVALUATION.md`, `REQUIREMENTS.md` (R1 and R7 status), `FINAL_RELEASE_REPORT.md`. Report the live results as live, next to (not instead of) the demo results. Do not edit expected values to improve a score.
- Commit the results file (it contains no secrets; check with `git diff`), never `.env`:

```powershell
git status --short            # .env must not appear
git add evaluation/results docs README.md REQUIREMENTS.md
git commit -m "Add live LLM benchmark results"
```

## 7. Render environment variables

In the Render dashboard (Blueprint from `render.yaml`, or the service's Environment tab) set: `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL` (the same verified model id; `render.yaml` carries a researched name that may need changing), `LLM_API_KEY` (marked `sync: false`, so Render prompts for it and it is never in the repo), `APP_DB_PATH=/tmp/app.db`, optionally `FALLBACK_TO_DEMO`. Never commit the key. After deploy, open `/api/health` on the service URL and confirm `execution_mode: live_llm`. A running service must be redeployed or restarted for env changes to take effect. Rate limiting is per session and per IP in memory; the Dockerfile starts uvicorn with `--proxy-headers`.

## 8. If quota is exhausted

- Interactive app: with `FALLBACK_TO_DEMO=true` (default), a quota, unavailable or timeout error makes the request answer via the rule-based planner, **labelled**: `meta.fallback_note`, a notice in the UI, and an audit record with mode `demo_rules` and error category `provider_quota_fallback`. Say so on camera; never present these answers as LLM output. With `FALLBACK_TO_DEMO=false`, the user sees an explicit provider-failure message and nothing runs.
- A bad key (401/403) or malformed model output is not a fallback case; it is shown as a provider failure.
- Benchmark: see step 5 (`not_executed`, excluded from accuracy). Wait for the daily reset or switch to the other provider and run the remaining ids.
- For a demo with no network or no quota left: use demo mode (`FORCE_DEMO_MODE=true`), as described in `docs/DEMO_SCRIPT.md`.
