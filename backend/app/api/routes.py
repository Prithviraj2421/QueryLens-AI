"""HTTP API. Thin layer: validation, session scoping, rate/concurrency limits, safe errors."""
from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from app.agent.factory import Services
from app.models.schemas import (
    AskRequest, AskResponse, AuditRecord, Digest, Health, SavedQuestion, SavedQuestionCreate, Schedule, ScheduleCreate,
)

SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

STARTERS = [
    "What is net revenue by region?",
    "Show monthly net revenue for 2026",
    "Which product category has the highest return rate?",
    "Compare online and offline net revenue",
    "What percentage of purchasing customers are repeat customers?",
    "Top 5 products by gross profit",
]


class RateLimiter:
    """Sliding-window per-key limiter (in-memory; fine for a single-instance demo)."""
    def __init__(self, per_minute: int) -> None:
        self.per_minute, self.hits, self.lock = per_minute, defaultdict(deque), threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= self.per_minute:
                return False
            q.append(now)
            if len(self.hits) > 5000:           # bound memory
                for k in [k for k, v in self.hits.items() if not v][:1000]:
                    del self.hits[k]
            return True


def build_router(svc: Services) -> APIRouter:
    r = APIRouter(prefix="/api")
    limiter = RateLimiter(svc.settings.rate_limit_per_minute)
    sem = threading.BoundedSemaphore(svc.settings.max_concurrent_requests)

    def session_id(x_session_id: Optional[str] = Header(default=None)) -> str:
        if not x_session_id or not SESSION_RE.match(x_session_id):
            raise HTTPException(400, "Missing or invalid X-Session-Id header (8-64 chars: letters, digits, _ or -).")
        return x_session_id

    def rate_limit(request: Request, sid: str = Depends(session_id)) -> str:
        ip = request.client.host if request.client else "unknown"
        if not limiter.allow(f"s:{sid}") or not limiter.allow(f"ip:{ip}"):
            raise HTTPException(429, "Too many requests. Please slow down and retry in a minute.")
        return sid

    def ctx_payload(sid: str) -> dict[str, Any]:
        from app.context import manager as ctxm
        ctx = svc.store.get_context(sid)
        return {"context": ctx.model_dump(), "chips": [c.model_dump() for c in ctxm.chips_from_context(ctx)]}

    def run_agent(sid: str, req: AskRequest) -> AskResponse:
        if not sem.acquire(blocking=False):
            raise HTTPException(503, "QueryLens is busy handling other requests. Please retry in a few seconds.")
        try:
            return svc.agent.ask(sid, req)
        finally:
            sem.release()

    # ---------------------------------------------------------------- meta
    @r.get("/health", response_model=Health)
    def health() -> Health:
        try:
            svc.schema.allowed_relations()
            ok = True
        except Exception:  # noqa: BLE001
            ok = False
        return Health(status="ok" if ok else "degraded", db_connected=ok, execution_mode=svc.provider.mode,
                      llm_configured=svc.provider.mode == "live_llm", provider=svc.provider.name, model=svc.provider.model,
                      dataset_version=svc.dictionary.dataset_version, metric_dictionary_version=svc.dictionary.version,
                      max_rows=svc.settings.max_rows, timeout_s=svc.settings.query_timeout_s)

    @r.get("/suggestions")
    def suggestions() -> dict[str, Any]:
        return {"questions": STARTERS}

    # ---------------------------------------------------------------- ask
    @r.post("/ask", response_model=AskResponse)
    async def ask(req: AskRequest, sid: str = Depends(rate_limit)) -> AskResponse:
        return await run_in_threadpool(run_agent, sid, req)

    @r.get("/context")
    def get_context(sid: str = Depends(session_id)) -> dict[str, Any]:
        return ctx_payload(sid)

    @r.post("/context/reset")
    def reset_context(sid: str = Depends(session_id)) -> dict[str, Any]:
        svc.store.reset_context(sid)
        return ctx_payload(sid)

    # ---------------------------------------------------------------- schema / metrics
    @r.get("/schema")
    def schema() -> dict[str, Any]:
        return svc.schema.explorer()

    @r.get("/schema/preview/{name}")
    def preview(name: str) -> dict[str, Any]:
        try:
            return svc.schema.preview(name)
        except KeyError:
            raise HTTPException(404, "Unknown or unapproved table/view.")

    @r.get("/metrics")
    def metrics() -> dict[str, Any]:
        raw = svc.dictionary.raw()
        return {"version": svc.dictionary.version, "dataset_version": svc.dictionary.dataset_version,
                "global_rules": raw.get("global_rules", {}), "grains": raw.get("grains", {}),
                "metrics": raw.get("metrics", []), "dimensions": raw.get("dimensions", []),
                "query_patterns": raw.get("query_patterns", [])}

    # ---------------------------------------------------------------- audit
    @r.get("/audit", response_model=list[AuditRecord])
    def audit(status: Optional[str] = Query(default=None, pattern="^(success|refused|error|clarification|other)$"), q: Optional[str] = Query(default=None, max_length=100),
              limit: int = Query(default=100, ge=1, le=500), sid: str = Depends(session_id)) -> list[AuditRecord]:
        return svc.store.list_audit(sid, status=status, q=q, limit=limit)

    @r.get("/audit/{request_id}", response_model=AuditRecord)
    def audit_one(request_id: str, sid: str = Depends(session_id)) -> AuditRecord:
        rec = svc.store.get_audit(sid, request_id)
        if rec is None:
            raise HTTPException(404, "No such audit record in this session.")
        return rec

    # ---------------------------------------------------------------- evaluation (saved results only)
    @r.get("/evaluation")
    def evaluation() -> dict[str, Any]:
        p = svc.settings.eval_results_path
        if not p.exists():
            return {"available": False, "hint": "Run: python evaluation/run_benchmark.py --mode demo|live"}
        data = json.loads(p.read_text(encoding="utf-8"))
        data["available"] = True
        data["source"] = "saved_results"
        return data

    # ---------------------------------------------------------------- saved questions
    @r.get("/saved", response_model=list[SavedQuestion])
    def saved_list(sid: str = Depends(session_id)) -> list[SavedQuestion]:
        return svc.store.list_saved(sid)

    @r.post("/saved", response_model=SavedQuestion)
    def saved_add(body: SavedQuestionCreate, sid: str = Depends(rate_limit)) -> SavedQuestion:
        return svc.store.add_saved(sid, body)

    @r.delete("/saved/{saved_id}")
    def saved_delete(saved_id: int, sid: str = Depends(session_id)) -> dict[str, bool]:
        return {"deleted": svc.store.delete_saved(sid, saved_id)}

    @r.patch("/saved/{saved_id}", response_model=SavedQuestion)
    def saved_patch(saved_id: int, body: dict[str, Any], sid: str = Depends(session_id)) -> SavedQuestion:
        rec = svc.store.update_saved_folder(sid, saved_id, folder=body.get("folder"), title=body.get("title"))
        if rec is None:
            raise HTTPException(404, "No such saved question.")
        return rec

    @r.post("/saved/{saved_id}/run", response_model=AskResponse)
    async def saved_run(saved_id: int, sid: str = Depends(rate_limit)) -> AskResponse:
        sq = svc.store.get_saved(sid, saved_id)
        if sq is None:
            raise HTTPException(404, "No such saved question.")
        resp = await run_in_threadpool(run_agent, sid, AskRequest(question=sq.question, reset_context=True))
        svc.store.touch_saved(sid, saved_id)
        return resp

    # ---------------------------------------------------------------- simulated schedules / digests
    @r.get("/schedules", response_model=list[Schedule])
    def schedules(sid: str = Depends(session_id)) -> list[Schedule]:
        return svc.store.list_schedules(sid)

    @r.post("/schedules", response_model=Schedule)
    def schedule_add(body: ScheduleCreate, sid: str = Depends(rate_limit)) -> Schedule:
        if svc.store.get_saved(sid, body.saved_question_id) is None:
            raise HTTPException(404, "No such saved question.")
        return svc.store.add_schedule(sid, body.saved_question_id, body.frequency)

    @r.delete("/schedules/{schedule_id}")
    def schedule_delete(schedule_id: int, sid: str = Depends(session_id)) -> dict[str, bool]:
        return {"deleted": svc.store.delete_schedule(sid, schedule_id)}

    @r.post("/schedules/{schedule_id}/run", response_model=Digest)
    async def schedule_run(schedule_id: int, sid: str = Depends(rate_limit)) -> Digest:
        sch = svc.store.get_schedule(sid, schedule_id)
        sq = svc.store.get_saved(sid, sch.saved_question_id) if sch else None
        if sch is None or sq is None:
            raise HTTPException(404, "No such schedule.")
        resp = await run_in_threadpool(run_agent, sid, AskRequest(question=sq.question, reset_context=True))
        headline = (resp.explanation.answer if resp.explanation else resp.message) or resp.outcome
        digest = svc.store.add_digest(sid, schedule_id, sch.saved_question_id, resp.outcome, headline[:400],
                                      resp.meta.row_count)
        svc.store.touch_schedule(sid, schedule_id)
        return digest

    @r.get("/digests", response_model=list[Digest])
    def digests(sid: str = Depends(session_id)) -> list[Digest]:
        return svc.store.list_digests(sid)

    return r
