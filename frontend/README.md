# QueryLens AI - frontend

React 18 + TypeScript + Vite + Tailwind 3 + Recharts + Zustand. Hash routing (works when FastAPI serves `dist/` at `/`). No external CDNs or fonts.

## Scripts
- `npm run dev` - dev server on :5173, proxies `/api` to http://127.0.0.1:8000
- `npm run build` - typecheck + production build into `dist/`
- `npm run typecheck`, `npm test` (vitest + Testing Library), `npm run preview`

## Mock mode
Open `http://localhost:5173/?mock=1` (or set `VITE_MOCK=1`) to serve fixtures from `src/services/mockData.ts` / `mock.ts` / `mockSchema.ts`. A permanent amber "MOCK DATA" banner is shown. Trigger outcomes by question keywords: `drop` (refused), `best`/`clarify`, `weather` (unsupported), `empty`, `timeout`, `provider`, `internal`, `network` (fetch failure), `429`; `trend`, `total`, `share`, `scatter`, `compare` select chart types; default is a bar chart.

## Layout
`src/services` API client (X-Session-Id from localStorage, typed `ApiError`), `src/store` Zustand, `src/lib` format/csv/sqlHighlight/chart utils, `src/components` reusable UI, `src/pages` the five workspaces, `src/types/api.ts` mirrors `backend/app/models/schemas.py`.

Extra mock triggers: `quota` (provider failure, quota wording), `fallback` (answer carrying `meta.fallback_note`), `truncated` (result truncated to the row limit).

## What the answer card claims
- The header shows the execution mode from `meta` (`Live LLM: provider/model` or `Rule-based demo planner - not an LLM`). When `meta.fallback_note` is set, an amber notice says the rule-based planner answered because the live LLM was unavailable.
- "Interpreted as" shows `resolved_question`. The Evidence tab lists "Checks performed", built only from fields the backend returned (`meta.validation`, the `sql_validation` trace step, `explanation.verifications`, truncation flags). The checks confirm safe execution and arithmetic consistency; they do not prove the question was interpreted correctly.
- Entity context chips are labelled "Top result: ..." because they are remembered for follow-ups and are not applied as filters.
- The Evaluation Lab renders the saved benchmark JSON defensively (summary, holdout, optional `unseen_holdout`, `dataset_sha256`, `false_refusal_rate`, `must_succeed_*`, `p95_latency_ms`). If p95 is absent it is derived from per-test latencies and labelled as such. Security block rate, false-refusal rate and semantic accuracy are shown separately.

## Dependency advisories
`npm audit --omit=dev` reported `react-router` 6.0.0-7.18.2 advisories (open-redirect in `<Link>`/`useNavigate`/`redirect()`, SSR-hydration `deserializeErrors`, `matchPath` ReDoS). No 6.x release contains the fix (6.30.6 is the last 6.x), so `react-router-dom` was upgraded to 7.18.7 (the app uses only `HashRouter`, `Routes`, `Route`, `NavLink`, `Navigate`, imported from `react-router-dom`, which still works in v7). Typecheck, the test suite, the production build and hash routing in the real app were re-checked after the upgrade; `npm audit --omit=dev` now reports 0 vulnerabilities. The SSR-hydration advisory never applied here (client-only SPA, no SSR).

`npm audit` (including dev dependencies) still lists advisories in the dev toolchain (`esbuild`/`vite` 5, `vitest` 2 and its `tinypool`/`@vitest/mocker`). Fixes require major upgrades (vite 8, vitest 5) and the issues affect only the local dev server / test runner, not the shipped bundle, so they were left unchanged.
