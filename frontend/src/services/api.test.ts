import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";

const json = (body: unknown, init: ResponseInit = {}) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" }, ...init });

describe("api client", () => {
  beforeEach(() => { sessionStorage.clear(); localStorage.clear(); });
  afterEach(() => vi.unstubAllGlobals());

  it("sends X-Session-Id (persisted UUID) and JSON body to /api/ask", async () => {
    const f = vi.fn(async () => json({ outcome: "success" }));
    vi.stubGlobal("fetch", f);
    await api.ask("hello");
    await api.health();
    const calls = f.mock.calls as unknown as [string, RequestInit][];
    const h1 = calls[0][1].headers as Record<string, string>;
    const h2 = calls[1][1].headers as Record<string, string>;
    expect(calls[0][0]).toBe("/api/ask");
    expect(h1["X-Session-Id"]).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(h2["X-Session-Id"]).toBe(h1["X-Session-Id"]);
    expect(JSON.parse(calls[0][1].body as string)).toEqual({ question: "hello", reset_context: false });
  });
  it("maps fetch failures to a network ApiError", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api.health()).rejects.toMatchObject({ kind: "network" });
  });
  it("maps 429 to rate_limited with Retry-After", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "slow down" }, { status: 429, headers: { "Retry-After": "12" } })));
    const e = await api.ask("x").catch((x) => x as ApiError);
    expect(e).toBeInstanceOf(ApiError);
    expect(e).toMatchObject({ kind: "rate_limited", status: 429, retryAfterS: 12, message: "slow down" });
  });
  it("maps non-2xx to http error using the detail field", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json({ detail: "bad session" }, { status: 422 })));
    await expect(api.schema()).rejects.toMatchObject({ kind: "http", status: 422, message: "bad session" });
  });
  it("maps non-JSON success bodies to invalid_response", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>", { status: 200 })));
    await expect(api.health()).rejects.toMatchObject({ kind: "invalid_response" });
  });
  it("builds the audit query string", async () => {
    const f = vi.fn(async () => json([]));
    vi.stubGlobal("fetch", f);
    await api.audit({ status: "refused", q: "drop" });
    expect((f.mock.calls[0] as unknown[])[0]).toBe("/api/audit?status=refused&q=drop&limit=100");
  });
});
