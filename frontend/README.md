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
