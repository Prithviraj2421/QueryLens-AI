# Trade-offs

| Decision | Chosen | Alternative | Why | Cost |
|---|---|---|---|---|
| Analytics database | SQLite file, opened `mode=ro` | PostgreSQL/Supabase/DuckDB | Zero-ops, free hosting, file baked into the image, real read-only URI, authorizer and progress handler (true timeout) | Single node, no concurrency scaling, no roles; SQLite SQL dialect only |
| Two databases | Read-only `retail.db` + writable `app.db` | One DB with permissions | The query path physically cannot reach audit/session tables | Two files to manage; `app.db` is ephemeral on free hosting |
| Money | Integer paise in tables, INR in views | Floats | No rounding drift in sums; benchmark references recomputed in integers | Views must be used for display-ready values |
| Business logic | In SQL views + metric dictionary | Let the LLM write formulas | One definition of revenue/profit/return rate; fewer wrong joins | Authoring the semantic layer is real upfront work per customer |
| LLM integration | One OpenAI-compatible adapter via env vars | Per-vendor SDKs, LangChain | Works with Gemini compat endpoint, Groq, OpenRouter; no hardcoded model; small code | Lowest-common-denominator features; JSON mode quirks differ per provider; **unverified against a real endpoint** |
| Agent design | Plain function chain, one bounded correction | Multi-agent framework, vector DB | Schema fits in a prompt (~2k tokens); every step testable | Will not scale to hundreds of tables without retrieval |
| Safety | AST validator **and** DB-level enforcement | Validator only, or regex | Parser differentials are possible; the DB layer is the backstop | More code to maintain; SQLGlot dependency |
| Guard heuristics | Regex request guard before the LLM | LLM-based moderation | Cheap, deterministic, no data to a provider | Bypassable and can over-block; not the boundary |
| Explanations | Deterministic facts + numeric grounding; optional LLM sentence accepted only if grounded | Free LLM prose | Numbers cannot be invented | Less fluent narrative; no causal explanations by design |
| Demo mode | Rule-based planner, clearly labelled | Hide the missing key / mock responses | Reviewers can run the product without a key; same safety path and real data | It is not an LLM; brittle on paraphrase (holdout 5/16, unseen 27/39); benchmark score (40/41) optimistic |
| Evaluation | Result-table comparison vs independently verified references | LLM-as-judge, SQL string match | Objective and reproducible | Strict on column shape and sign convention (the one benchmark failure, Q25, is a sign flip); small samples |
| Follow-ups | Structured context (metric, dimensions, filters, period, last top entity) | Re-send chat history to the LLM | Inspectable chips, resettable, small prompts | Rules planner handles a bounded set of follow-up patterns (7/7 on the tuned benchmark; inheritance can still surprise) |
| Sessions | Random client UUID in `X-Session-Id` | Accounts/auth | Fits a demo; no sign-up friction | No real identity or authorisation |
| Frontend serving | FastAPI serves the built React app (one container) | Separate static host | One deploy, same origin, no CORS | Rebuild image for UI changes; ~747 kB single JS chunk |
| Hosting target | Render free Docker service | Cloud Run, Fly, Railway | Free, `render.yaml` blueprint, 750 h/month | Sleeps after ~15 min idle; ephemeral disk; **not deployed**; Docker image never built |
| Scheduling | Simulated digests on demand | Real scheduler + email | No SMTP/secrets/cron to secure in a demo | Not a real feature; label stays visible |
| Rate limiting | In-memory sliding window | Redis/gateway | Single instance demo | Resets on restart; not shared across instances |
| Unfamiliar wording | Refuse or ask for clarification (anti-substitution guard) | Map to the nearest known metric | A wrong confident answer is worse than "I can't answer that reliably" | Recall dropped: paraphrase holdout 9/16 -> 5/16; 9 of its 11 failures are safe refusals (one silent wrong-intent answer, H06, remains) |
| LLM outage / quota | Labelled fallback to the rule planner (`FALLBACK_TO_DEMO=true`) | Hard error, or silent fallback | The demo keeps working and the user is told (`fallback_note`, audit mode `demo_rules`); fallback answers are excluded from live accuracy | A fallback answer is not an LLM answer and is weaker; bad key and malformed output are not fallback cases |
| Body cap | ASGI middleware counting received bytes (16 KB) | Content-Length check only | Chunked requests cannot bypass it | Extra middleware; bad `Content-Length` returns 400 |
| Live-LLM evidence | Wire-format test against a local fake server | Mocked HTTP client only, or nothing | Exercises the real HTTP path, prompts and error mapping without a key | Proves plumbing, not model quality; no real model has been called |
| Tuned benchmark vs blind set | Report both, plus an unseen holdout | Quote only the best number | Honest signal of generalisation | The headline looks worse (69% unseen vs 97.6% tuned) |
| Totals for distinct counts | Suppress total/share where values are not additive (customers, orders) | Always sum | Distinct counts across groups do not add up | Less "completeness" in explanations |
| Dependency security | react-router 7, `npm audit --omit=dev` clean; dev-only advisories accepted | Upgrade the whole toolchain | Dev tools are not shipped; avoids a risky major upgrade late | Advisories in vite 5 / vitest 2 / esbuild remain for developers |
