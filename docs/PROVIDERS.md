# LLM providers and free hosting

Research date: 2026-12-15 (all "checked" dates are this day). Facts come from official docs fetched with a web-fetch tool, summarised by that tool. Free-tier terms change often: **verify at sign-up**. Model names are read from env vars and never hardcoded.

## Free-tier LLM APIs (OpenAI-compatible chat completions)

| Provider | Base URL | Models seen on official pages | Free-tier limits | JSON output | Sign-up friction |
|---|---|---|---|---|---|
| Google Gemini API | `https://generativelanguage.googleapis.com/v1beta/openai/` | Free of charge per pricing page: `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-4-hydrogen`, `gemini-2.5-flash-lite` (legacy, limited to prior users) | **Not published per model** in public docs; the rate-limit page points to AI Studio for your project's actual values and says limits are not guaranteed. A forum thread title (search result, unverified) mentions 20 RPD for `gemini-3.8-flash`. Limits are per project. | `response_format` with a Pydantic/JSON schema shown on compat page (beta); plain `json_object` not documented there | Google account + AI Studio key. Free-tier content is marked as used to improve Google products - do not send private data. |
| Groq | `https://api.groq.com/openai/v1` | Production: `llama-3.1-8b-instant`, `llama-3.3-70b-versatile`, `openai/gpt-oss-120b`, `openai/gpt-oss-20b`. Preview: `qwen/qwen3.8-27b`, others | Page shows Developer-plan base limits (e.g. `openai/gpt-oss-20b`: 10 RPM, 100 RPD, 8K TPM, 200K TPD); it has no separate free-plan table, so check your account limits page | `json_schema` strict mode on `openai/gpt-oss-20b`, `gpt-oss-120b`, `qwen/qwen3.8-27b`; `json_object` on all models. No streaming/tools with structured outputs. `n`>1, `logprobs` unsupported | Account only (card not mentioned on pages read) |
| OpenRouter (`:free` models) | `https://openrouter.ai/api/v1` | A structured-outputs-filtered query returned e.g. `z-ai/glm-5.3:free`, `meta/muse-ember-1.1:free`, `nvidia/nemotron-3.5-super-vl:free` (free list rotates) | 20 RPM; 50 RPD if <10 credits bought ever, 1000 RPD with >=10 credits | `json_schema` per *endpoint*; use `require_parameters: true` to route only to supporting endpoints | Account; free list changes, models come and go |
| Cerebras | `https://api.cerebras.ai/v1` | `gpt-oss-120b`, `qwen-3.8-27b`, `inkling-2-small` (preview) | "Free Trial" = $5 credit expiring after 30 days, e.g. `qwen-3.8-27b` 300 RPM, `gpt-oss-120b` 5 RPM; no RPD listed | `response_format` JSON schema; do not combine with `tools` on `gpt-oss-120b` | Account; trial credits are time-limited, not a permanent free tier |
| Mistral La Plateforme | `https://api.mistral.ai/v1` | Docs page read did not list current model ids | The tier page says Free mode has **no API usage**: chat completions return HTTP 402 until prepaid credits/paid plan | `response_format: {"type":"json_object"}` | Not usable for free API calls per docs read - excluded |

Sources: https://aistudio.google.com/docs/openai, /docs/models, /docs/pricing, /docs/rate-limits (redirected from ai.google.dev/gemini-api/docs/...); https://console.groq.com/docs/rate-limits, /docs/openai, /docs/structured-outputs, /docs/models; https://openrouter.ai/docs/api-reference/limits, https://openrouter.ai/docs/guides/features/structured-outputs, https://openrouter.ai/models?max_price=0&supported_parameters=structured_outputs; https://inference-docs.cerebras.ai/support/rate-limits, /models/overview, /resources/openai; https://docs.mistral.ai/deployment/laplateforme/tier/, /capabilities/structured_output/json_mode/. All checked 2026-12-15.

### Recommendation
**Primary: Gemini API** - the pricing page lists a free tier for several current text models, and the compat endpoint supports schema `response_format`. Use the lite model for cost/latency:
```
LLM_PROVIDER=gemini
LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
LLM_MODEL=gemini-3.5-flash-lite
LLM_API_KEY=
```
**Fallback: Groq** with a strict-schema model:
```
LLM_PROVIDER=groq
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-20b
LLM_API_KEY=
```
Caveats: (1) Gemini free-tier numeric limits could not be verified from official docs - read them in AI Studio after sign-up; (2) Gemini free-tier prompts may be used by Google, which is acceptable here only because the dataset is fictional; (3) Groq's page shows low daily caps (100 RPD shown for gpt-oss-20b), fine for a demo but tight for running the benchmark - run the benchmark against demo mode or space it out; (4) Gemini reasoning cannot be disabled on Gemini 3/4 models, so expect added latency; (5) the app must validate JSON with Pydantic regardless of provider guarantees and keep the demo-mode fallback.

## Free hosting options

| Host | Free status (checked 2026-12-15) | Sleep / cold start | Filesystem | Notes |
|---|---|---|---|---|
| Render free web service | Free plan, 750 instance-hours/month per workspace | Spins down after 15 min idle; ~1 min cold start | Ephemeral: SQLite writes lost on redeploy/restart/spin-down; no persistent disk | Docker runtime supported via `render.yaml` (`runtime: docker`, `plan: free`). Source: https://render.com/docs/free , https://render.com/docs/blueprint-spec |
| Hugging Face Spaces (Docker) | Docker Spaces **require a paid plan (PRO) to create**; only Static Spaces are free | Free hardware sleeps when unused | 50 GB non-persistent; persistence needs a paid Storage Bucket | Not free for this use. Source: https://huggingface.co/docs/hub/spaces-overview , /spaces-sdks-docker |
| Google Cloud Run | Monthly free quota per billing account (request-based services: 180k vCPU-s, 360k GiB-s, 2M requests) | Idle non-minimum instances are not billed (scale-to-zero implied, not stated on the page); cold starts expected | Not stated on pricing page; container filesystem treated as ephemeral | Requires a Google Cloud billing account (not explicitly stated on page; assumed). Source: https://cloud.google.com/run/pricing |
| Fly.io | New orgs start on Free plan with $1 credit and no card; $5/month allowance needs a card; all orgs "require a card" except linked orgs | Machines can auto-stop | Volumes $0.15/GB-month, billed even when detached | Not reliably free. Source: https://docs.fly.io/about/pricing |
| Railway | Free plan: $5/month usage, no card; 1 vCPU, 0.5 GB RAM, 1 GB ephemeral, 0.5 GB volume per service | "Designed for apps that can sleep"; detail not on page read | 0.5 GB volume available | Source: https://docs.railway.com/reference/pricing/plans |
| PythonAnywhere free | 100 CPU seconds (period not stated on the page read), 512 MiB disk, one web app that expires after one month | n/a | Persistent disk | Page read did not state ASGI/FastAPI support or outbound-internet rules - LLM calls from it are unverified. Source: https://help.pythonanywhere.com/pages/FreeAccountsFeatures/ |

### Recommendation
- **Primary: Render free web service (Docker).** Free, no persistent disk needed because `data/retail.db` is read-only and is baked into the image; `app.db` (sessions, audit) is ephemeral, so the audit log resets on restart - say so in the UI/README. Cold start of about a minute after 15 min idle: warm the app before a demo. Whether a card is required at sign-up was not verified.
- **Backup: Google Cloud Run** (free monthly quota; requires billing account) deploying the same Dockerfile.

### Deploy steps (Render)
1. Ensure the single-container `Dockerfile` builds the frontend, copies `backend/`, `data/` and listens on `$PORT` (Render injects it).
2. Add `render.yaml`:
```yaml
services:
  - type: web
    name: querylens
    runtime: docker
    plan: free
    dockerfilePath: ./Dockerfile
    healthCheckPath: /api/health
    envVars:
      - {key: LLM_PROVIDER, value: gemini}
      - {key: LLM_BASE_URL, value: "https://generativelanguage.googleapis.com/v1beta/openai/"}
      - {key: LLM_MODEL, value: gemini-3.5-flash-lite}
      - {key: LLM_API_KEY, sync: false}
      - {key: APP_DB_PATH, value: /tmp/app.db}
```
3. Push to GitHub; in the Render dashboard choose New > Blueprint, select the repo, and enter `LLM_API_KEY` when prompted (`sync: false` only prompts at initial creation).
4. Open the service URL; confirm `/api/health`. Without a key, the app runs in labelled demo mode.
(`/api/health` path and Dockerfile are assumptions to match to the actual implementation.)
