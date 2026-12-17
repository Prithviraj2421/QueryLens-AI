# Deploying QueryLens on Vercel

**Status: configured, NOT yet deployed.** Nothing here has been run on Vercel; the config was checked only locally
(`api/index.py` imported with `VERCEL=1`, health/ask/follow-up/SPA/404 verified through a test client). Vercel's docs
do not confirm every detail used (rewrite passes the original path; `includeFiles` for non-Python files), so the first
deploy is the real test - see "If something fails".

## What was added
| File | Purpose |
|---|---|
| `api/index.py` | ASGI entrypoint; puts `backend/` on `sys.path`, re-exports `app` (API **and** built frontend). |
| `vercel.json` | Builds the frontend (`cd frontend && npm ci / npm run build`), bundles `backend/app`, `data/` (incl. read-only `retail.db`), `evaluation/results`, `frontend/dist` into the function, rewrites every path to it, `maxDuration` 60 s (Hobby max is 300 s). |
| `requirements.txt` (root) | Runtime deps only (Vercel installs from the repo root). |
| `.python-version` | Pins Python 3.12. |
| `.vercelignore` | Keeps `.venv`, `node_modules`, tests and screenshots out of the upload. |
| `config.py` | When `VERCEL` is set, the writable app DB defaults to `/tmp/querylens/app.db` (the bundle is read-only). |

## Steps (need your Vercel account)
1. Push the repo to GitHub (`git push origin main`).
2. Vercel dashboard -> **Add New -> Project** -> import `Prithviraj2421/QueryLens-AI`.
3. Framework preset **Other**. Leave Root Directory as the repo root. Leave Build/Install/Output commands as detected from `vercel.json`.
4. **Environment Variables** (Production + Preview). Never commit these:
   - `LLM_PROVIDER`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` - see `docs/LIVE_LLM_SETUP.md`. Leave all blank to run in labelled demo mode.
   - `FALLBACK_TO_DEMO=true` (labelled rule-based answers if the free LLM quota runs out).
   - `CORS_ORIGINS` is not needed (same origin).
5. Deploy. Then open `https://<project>.vercel.app/api/health` - expect `"status":"ok"` and `execution_mode` `live_llm` or `demo_rules`.
6. Smoke test in the browser: ask "What is net revenue by region?", then "What about only Electronics?", then "delete all customers" (must be refused), then open Audit.

CLI alternative: `npm i -g vercel && vercel login && vercel --prod` from the repo root.

## Limitations of Vercel for this app (be upfront in the demo/README)
- **State is ephemeral.** Serverless instances only have `/tmp`, which is per instance and cleared when the instance is recycled.
  The audit log, conversation context (follow-ups), saved questions and digests live in `app.db` there. Under light use a warm instance
  usually serves consecutive requests, but a follow-up or audit entry can be lost if a different/new instance handles the request.
  The analytical DB (`retail.db`) is read-only and always present. For durable state use Render (persistent disk on a paid plan) or move
  `AppStore` to a hosted DB (e.g. Turso/Neon free tier) - not done.
- **In-memory rate limiting and the concurrency cap are per instance**, so they are only a soft protection on Vercel.
- **Cold starts** add latency on the first request after idle time.
- Function bundle includes `retail.db` (~1 MB) and the built frontend; well under size limits.

## If something fails
- `404` on `/api/...`: the rewrite did not preserve the path. Try renaming the rewrite destination to `/api/index.py`, or deploy with the
  documented alternative: remove `rewrites`, rename `api/index.py` to `app.py` at the repo root and set `[tool.vercel] entrypoint` in a `pyproject.toml`.
- `FileNotFoundError ... retail.db` or blank page: `includeFiles` did not bundle `data/**` or `frontend/dist/**`; check the deployment's "Source"/function file list.
- 500s: Vercel dashboard -> Deployment -> Logs. The app logs tracebacks server-side and returns a generic error to the client.
