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
| Demo mode | Rule-based planner, clearly labelled | Hide the missing key / mock responses | Reviewers can run the product without a key; same safety path and real data | It is not an LLM; brittle on paraphrase (holdout 9/16); benchmark score optimistic |
| Evaluation | Result-table comparison vs independently verified references | LLM-as-judge, SQL string match | Objective and reproducible | Strict on column shape (3 of 6 failures are shape-only); small sample |
| Follow-ups | Structured context (metric, dimensions, filters, period, last top entity) | Re-send chat history to the LLM | Inspectable chips, resettable, small prompts | Rules planner handles few follow-up patterns (57% on the benchmark) |
| Sessions | Random client UUID in `X-Session-Id` | Accounts/auth | Fits a demo; no sign-up friction | No real identity or authorisation |
| Frontend serving | FastAPI serves the built React app (one container) | Separate static host | One deploy, same origin, no CORS | Rebuild image for UI changes; ~712 kB single JS chunk |
| Hosting target | Render free Docker service | Cloud Run, Fly, Railway | Free, `render.yaml` blueprint, 750 h/month | Sleeps after ~15 min idle; ephemeral disk; not yet deployed |
| Scheduling | Simulated digests on demand | Real scheduler + email | No SMTP/secrets/cron to secure in a demo | Not a real feature; label stays visible |
| Rate limiting | In-memory sliding window | Redis/gateway | Single instance demo | Resets on restart; not shared across instances |
