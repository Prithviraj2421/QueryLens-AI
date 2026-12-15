import type {
  AskResponse, AuditRecord, ContextResponse, Digest, EvaluationData, Health, MetricsResponse,
  SavedQuestion, SavedQuestionCreate, Schedule, ScheduleCreate, SchemaExplorer, SchemaPreview,
  SuggestionsResponse,
} from "../types/api";
import { ApiError } from "./errors";
import { getSessionId } from "./session";
import { mockRequest } from "./mock";

export { ApiError } from "./errors";

/** Mock mode: ?mock=1 in the URL (remembered for the tab) or VITE_MOCK=1 at build/dev time. */
export function isMockMode(): boolean {
  if (import.meta.env.VITE_MOCK === "1") return true;
  try {
    const q = new URLSearchParams(window.location.search);
    if (q.get("mock") === "1") {
      sessionStorage.setItem("querylens.mock", "1");
      return true;
    }
    if (q.get("mock") === "0") sessionStorage.removeItem("querylens.mock");
    return sessionStorage.getItem("querylens.mock") === "1";
  } catch {
    return false;
  }
}

type Method = "GET" | "POST" | "PATCH" | "DELETE";

async function parseDetail(res: Response): Promise<string> {
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const d = (body as { detail: unknown }).detail;
      return typeof d === "string" ? d : JSON.stringify(d);
    }
  } catch {
    /* body was not JSON: fall through to the status text */
  }
  return res.statusText || `HTTP ${res.status}`;
}

export async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  if (isMockMode()) return mockRequest<T>(method, path, body);
  let res: Response;
  try {
    res = await fetch(path, {
      method,
      headers: {
        Accept: "application/json",
        "X-Session-Id": getSessionId(),
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (e) {
    throw new ApiError("network", e instanceof Error ? `Cannot reach the QueryLens server (${e.message}).` : "Cannot reach the QueryLens server.");
  }
  if (res.status === 429) {
    const ra = Number(res.headers.get("Retry-After"));
    throw new ApiError("rate_limited", await parseDetail(res), 429, Number.isFinite(ra) && ra > 0 ? ra : null);
  }
  if (!res.ok) throw new ApiError("http", await parseDetail(res), res.status);
  if (res.status === 204) return undefined as T;
  try {
    return (await res.json()) as T;
  } catch {
    throw new ApiError("invalid_response", "The server returned a response that is not valid JSON.", res.status);
  }
}

const enc = encodeURIComponent;

export const api = {
  health: () => request<Health>("GET", "/api/health"),
  suggestions: () => request<SuggestionsResponse>("GET", "/api/suggestions"),
  ask: (question: string, resetContext = false) =>
    request<AskResponse>("POST", "/api/ask", { question, reset_context: resetContext }),
  context: () => request<ContextResponse>("GET", "/api/context"),
  resetContext: () => request<ContextResponse>("POST", "/api/context/reset"),
  schema: () => request<SchemaExplorer>("GET", "/api/schema"),
  preview: (name: string) => request<SchemaPreview>("GET", `/api/schema/preview/${enc(name)}`),
  metrics: () => request<MetricsResponse>("GET", "/api/metrics"),
  audit: (opts: { status?: string; q?: string; limit?: number } = {}) => {
    const p = new URLSearchParams();
    if (opts.status) p.set("status", opts.status);
    if (opts.q) p.set("q", opts.q);
    p.set("limit", String(opts.limit ?? 100));
    return request<AuditRecord[]>("GET", `/api/audit?${p.toString()}`);
  },
  evaluation: () => request<EvaluationData>("GET", "/api/evaluation"),
  saved: () => request<SavedQuestion[]>("GET", "/api/saved"),
  save: (b: SavedQuestionCreate) => request<SavedQuestion>("POST", "/api/saved", b),
  deleteSaved: (id: number) => request<unknown>("DELETE", `/api/saved/${id}`),
  patchSaved: (id: number, b: { folder?: string; title?: string }) => request<SavedQuestion>("PATCH", `/api/saved/${id}`, b),
  runSaved: (id: number) => request<AskResponse>("POST", `/api/saved/${id}/run`),
  schedules: () => request<Schedule[]>("GET", "/api/schedules"),
  createSchedule: (b: ScheduleCreate) => request<Schedule>("POST", "/api/schedules", b),
  deleteSchedule: (id: number) => request<unknown>("DELETE", `/api/schedules/${id}`),
  runSchedule: (id: number) => request<Digest>("POST", `/api/schedules/${id}/run`),
  digests: () => request<Digest[]>("GET", "/api/digests"),
};
