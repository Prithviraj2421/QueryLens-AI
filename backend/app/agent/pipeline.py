"""The analyst pipeline: question -> plan -> validated SQL -> execution -> evidence -> audit.

Stages (each recorded in the response `trace`):
  guard -> context -> plan -> validate+execute (bounded correction) -> inspect -> chart -> explain -> context update -> audit
Every outcome (including refusals and failures) is written to the audit log.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.agent import explain as ex
from app.agent.guard import check_question
from app.audit.store import AppStore
from app.config import Settings
from app.context import manager as ctxm
from app.execution.executor import ExecutionResult, SafeQueryGateway
from app.models.schemas import (
    AskRequest, AskResponse, AuditRecord, ChartSpec, ConversationContext, ExecutionMeta, Explanation,
    ResultTable, SQLPlan, TraceStep,
)
from app.providers.base import PlannerProvider, ProviderError, build_planner_prompts
from app.schema.introspect import SchemaService
from app.security.validator import ValidationResult
from app.semantics.dictionary import BusinessDictionary
from app.visualization.charts import build_chart, infer_columns

log = logging.getLogger("querylens.pipeline")

# Validator categories that are *security* refusals: never retried, never "corrected" by the LLM.
SECURITY_CATEGORIES = {
    "write_operation", "ddl", "multiple_statements", "pragma", "attach", "extension",
    "transaction", "system_metadata", "forbidden_function",
}
# Categories where one bounded self-correction attempt is reasonable (ordinary generation mistakes).
CORRECTABLE_VALIDATION = {"parse_error", "unsupported_syntax", "unapproved_relation", "empty", "too_long"}
CORRECTABLE_EXEC = {"no_such_table", "no_such_column", "syntax", "error"}

PROVIDER_MESSAGES = {
    "missing_key": "The LLM provider rejected the API key (or none is configured). No query was run.",
    "quota": "The LLM provider's free-tier quota or rate limit was reached. Please retry shortly - nothing was run.",
    "unavailable": "The LLM provider is currently unavailable. Please retry shortly - nothing was run.",
    "timeout": "The LLM provider took too long to respond. Please retry - nothing was run.",
    "invalid_response": "The LLM returned a response QueryLens could not safely interpret, so nothing was run.",
}


class AnalystAgent:
    def __init__(self, settings: Settings, schema: SchemaService, dictionary: BusinessDictionary,
                 gateway: SafeQueryGateway, store: AppStore, provider: PlannerProvider,
                 fallback: Optional[PlannerProvider] = None) -> None:
        self.s, self.schema, self.dictionary = settings, schema, dictionary
        self.gateway, self.store, self.provider = gateway, store, provider
        self.fallback = fallback        # rule-based planner used (and labelled) only when the live LLM is unavailable

    # ------------------------------------------------------------------ public
    def ask(self, session_id: str, req: AskRequest) -> AskResponse:
        t_start = time.perf_counter()
        request_id = uuid.uuid4().hex[:12]
        trace: list[TraceStep] = []
        question = req.question.strip()
        ctx = ConversationContext()
        meta = ExecutionMeta(request_id=request_id, row_limit=self.s.max_rows, timeout_s=self.s.query_timeout_s,
                             execution_mode=self.provider.mode, provider=self.provider.name, model=self.provider.model)
        audit = AuditRecord(request_id=request_id, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                            session_id=session_id, question=question[:500], outcome="internal_error",
                            execution_mode=self.provider.mode, provider=self.provider.name, model=self.provider.model)
        resp: Optional[AskResponse] = None
        try:
            if req.reset_context:
                self.store.reset_context(session_id)
            ctx = self.store.get_context(session_id)
            resp = self._run(session_id, question, ctx, meta, audit, trace)
        except Exception:  # noqa: BLE001 - last-resort boundary; logged with traceback, user gets a safe message
            log.exception("internal error request_id=%s", request_id)
            audit.outcome, audit.error_category = "internal_error", "internal"
            resp = self._fail(session_id, question, ctx, meta, "internal_error",
                              "Something went wrong inside QueryLens. The request was recorded; please try again.", trace)
        meta.total_ms = round((time.perf_counter() - t_start) * 1000, 1)
        resp.meta = meta
        resp.trace = trace
        audit.duration_ms = meta.duration_ms if meta.duration_ms else None
        audit.row_count, audit.truncated = (meta.row_count, meta.truncated) if resp.table else (None, None)
        audit.outcome = resp.outcome
        audit.sql = resp.sql
        audit.resolved_question = resp.resolved_question or None
        audit.refusal_category = resp.refusal_category or audit.refusal_category
        audit.validation_outcome = meta.validation
        try:
            self.store.write_audit(audit)
        except Exception:  # noqa: BLE001
            log.exception("audit write failed request_id=%s", request_id)
        return resp

    # ------------------------------------------------------------------ core
    def _run(self, session_id: str, question: str, ctx: ConversationContext, meta: ExecutionMeta,
             audit: AuditRecord, trace: list[TraceStep]) -> AskResponse:
        # 1. request guard (Layer 1) --------------------------------------------------------------
        t = time.perf_counter()
        verdict = check_question(question, self.s.max_question_chars)
        trace.append(TraceStep(stage="request_validation", status="ok" if verdict.ok else "failed",
                               detail="accepted" if verdict.ok else f"refused: {verdict.category}",
                               duration_ms=_ms(t)))
        if not verdict.ok:
            audit.refusal_category, audit.execution_status = verdict.category, "not_run"
            outcome = "refused" if verdict.category in ("write_operation", "prompt_injection") else "unsupported"
            return self._fail(session_id, question, ctx, meta, outcome, verdict.message, trace,
                              refusal_category=verdict.category)

        # 2-4. planning with a bounded correction loop -------------------------------------------
        plan: Optional[SQLPlan] = None
        vres: Optional[ValidationResult] = None
        eres: Optional[ExecutionResult] = None
        correction: Optional[str] = None
        max_attempts = 2
        active = self.provider
        for attempt in range(1, max_attempts + 1):
            meta.attempts = attempt
            t = time.perf_counter()
            try:
                system, user = build_planner_prompts(
                    self.schema.prompt_context(question, ctx), self.dictionary.prompt_block(self.dictionary.match_metrics(question) or None),
                    ctxm.context_prompt(ctx), question, correction)
                plan = active.plan(system, user)
                meta.llm_calls += 1 if active.mode == "live_llm" else 0
            except ProviderError as e:
                trace.append(TraceStep(stage="plan", status="failed", detail=f"provider error: {e.kind}", duration_ms=_ms(t)))
                if (self.fallback is not None and self.s.fallback_to_demo and e.kind in ("quota", "unavailable", "timeout")
                        and active is not self.fallback):
                    # Explicit, labelled degradation: never presented as an LLM answer.
                    active = self.fallback
                    meta.execution_mode, meta.provider, meta.model = active.mode, active.name, active.model
                    audit.execution_mode, audit.provider, audit.model = active.mode, active.name, active.model
                    meta.fallback_note = (f"The live LLM was unavailable ({e.kind}). This answer was produced by the rule-based "
                                          "demo planner, NOT by the LLM.")
                    audit.error_category = f"provider_{e.kind}_fallback"
                    trace.append(TraceStep(stage="fallback", status="ok", detail="switched to rule-based demo planner for this request"))
                    try:
                        plan = active.plan(system, user)
                    except ProviderError:
                        plan = None
                    if plan is not None:
                        trace.append(TraceStep(stage="plan", status="ok", detail=f"{plan.status}; intent={plan.intent or 'n/a'} (demo planner)", duration_ms=_ms(t)))
                        e = None
                if e is not None:
                    audit.error_category, audit.execution_status = f"provider_{e.kind}", "not_run"
                    return self._fail(session_id, question, ctx, meta, "provider_failure",
                                  PROVIDER_MESSAGES.get(e.kind, "The LLM provider failed."), trace)
            trace.append(TraceStep(stage="plan", status="ok", detail=f"{plan.status}; intent={plan.intent or 'n/a'}", duration_ms=_ms(t)))

            if plan.status == "clarify":
                q = plan.clarification_question or "Could you tell me which metric and breakdown you want?"
                return self._base(session_id, question, ctx, meta, plan, "clarification_required", q, trace,
                                  clarification_question=q, suggestions=self._suggestions(ctx, plan))
            if plan.status == "unsupported" or not plan.sql:
                msg = plan.unsupported_reason or "That question cannot be answered from the RetailIQ database."
                audit.execution_status = "not_run"
                return self._base(session_id, question, ctx, meta, plan, "unsupported", msg, trace,
                                  suggestions=self._starter())

            # 5-6. validate + execute (security gateway) ------------------------------------------
            t = time.perf_counter()
            vres, eres = self.gateway.run(plan.sql)
            if not vres.ok:
                meta.validation = "blocked"
                audit.refusal_category, audit.execution_status = vres.category, "blocked"
                trace.append(TraceStep(stage="sql_validation", status="failed", detail=f"{vres.category}: {vres.reason}", duration_ms=_ms(t)))
                if vres.category in SECURITY_CATEGORIES:
                    return self._base(session_id, question, ctx, meta, plan, "refused",
                                      f"The generated query was blocked by the SQL safety validator ({vres.category}). "
                                      f"{vres.reason} Nothing was executed.", trace, refusal_category=vres.category, keep_sql=True)
                if vres.category in CORRECTABLE_VALIDATION and attempt < max_attempts:
                    correction = f"The previous SQL was rejected: {vres.reason}. Use only the approved relations listed in SCHEMA."
                    continue
                outcome = "unsupported" if vres.category == "unapproved_relation" else "generation_failure"
                msg = ("That would need data that is not in the RetailIQ database." if outcome == "unsupported"
                       else "QueryLens could not produce a valid query for that question. Try rephrasing it.")
                return self._base(session_id, question, ctx, meta, plan, outcome, msg, trace,
                                  refusal_category=vres.category, keep_sql=True, suggestions=self._starter())
            meta.validation = "passed"
            trace.append(TraceStep(stage="sql_validation", status="ok", detail=f"read-only SELECT over: {', '.join(vres.relations)}", duration_ms=0))
            assert eres is not None
            audit.execution_status = eres.status
            trace.append(TraceStep(stage="execution", status="ok" if eres.status == "ok" else "failed",
                                   detail=f"{eres.status}; {eres.row_count} rows; {eres.duration_ms:.0f} ms",
                                   duration_ms=eres.duration_ms))
            meta.duration_ms = eres.duration_ms
            if eres.status == "timeout":
                audit.error_category = "timeout"
                return self._base(session_id, question, ctx, meta, plan, "timeout",
                                  f"The query was stopped after {self.s.query_timeout_s:g}s (execution time limit). "
                                  "Try narrowing the question (a shorter period or fewer groupings).", trace, keep_sql=True)
            if eres.status == "error":
                audit.error_category = eres.error_category
                if eres.error_category in CORRECTABLE_EXEC and attempt < max_attempts:
                    correction = f"The previous SQL failed to execute: {eres.error_message}"
                    continue
                return self._base(session_id, question, ctx, meta, plan, "generation_failure",
                                  "The generated query failed to run. Try rephrasing the question.", trace, keep_sql=True)
            if eres.status == "blocked":
                audit.refusal_category = eres.error_category
                return self._base(session_id, question, ctx, meta, plan, "refused",
                                  "The database layer refused this query (read-only enforcement).", trace,
                                  refusal_category=eres.error_category or "authorizer_denied", keep_sql=True)
            break
        assert plan is not None and eres is not None and vres is not None

        # 7. inspect result -----------------------------------------------------------------------
        t = time.perf_counter()
        meta.row_count, meta.truncated = eres.row_count, eres.truncated
        cols = infer_columns(eres.columns, eres.rows, _metric_units(self.dictionary, plan.metrics))
        table = ResultTable(columns=cols, rows=eres.rows, row_count=eres.row_count, truncated=eres.truncated, row_limit=self.s.max_rows)
        trace.append(TraceStep(stage="inspect_result", status="ok", detail=f"{eres.row_count} rows x {len(cols)} columns", duration_ms=_ms(t)))
        chart = build_chart(cols, eres.rows, intent=plan.intent, chart_hint=plan.chart_hint, truncated=eres.truncated, title=plan.resolved_question)
        trace.append(TraceStep(stage="chart_selection", status="ok", detail=f"{chart.type}: {chart.reason}", duration_ms=0))

        refs = self.dictionary.refs([m for m in plan.metrics if self.dictionary.get(m)])
        if eres.row_count == 0:
            expl = Explanation(answer="The query ran successfully but matched no rows - this is an empty result, not a value of zero.",
                               interpretation=["Check the filters/period: the data covers 2025-01-01 to 2026-11-30."],
                               assumptions=list(plan.assumptions), query_explanation=plan.query_explanation, verifications=[])
            return self._finish(session_id, question, ctx, meta, plan, "empty_result", expl, table, chart, refs, eres, trace,
                                message="No rows matched.")
        # 8-9. grounded explanation ---------------------------------------------------------------
        t = time.perf_counter()
        expl = ex.build_explanation(plan, table, chart, plan.sql or "", [], [])
        if self.s.explain_with_llm and self.provider.mode == "live_llm":
            self._llm_narrative(expl, table, plan, meta)
        trace.append(TraceStep(stage="explain", status="ok",
                               detail=f"{len(expl.facts)} facts; checks: " + ", ".join(f"{v.name}={'pass' if v.passed else 'FAIL'}" for v in expl.verifications),
                               duration_ms=_ms(t)))
        return self._finish(session_id, question, ctx, meta, plan, "success", expl, table, chart, refs, eres, trace)

    # ------------------------------------------------------------------ helpers
    def _llm_narrative(self, expl: Explanation, table: ResultTable, plan: SQLPlan, meta: ExecutionMeta) -> None:
        """Optional LLM interpretation, accepted only if every number in it is grounded in the result."""
        facts = "\n".join(f"- {f.label}: {f.formatted}" for f in expl.facts)
        system = ("You write one or two plain-English sentences interpreting analytics results. Use ONLY the numbers in FACTS. "
                  "Do not state causes or reasons, do not speculate, do not mention numbers not listed.")
        user = f"QUESTION: {plan.resolved_question}\nHEADLINE: {expl.answer}\nFACTS:\n{facts}"
        try:
            text = self.provider.complete_text(system, user).strip()
            meta.llm_calls += 1
        except (ProviderError, NotImplementedError):
            return
        ok, detail = ex.numeric_claims_grounded(text, table, expl.facts, extra=expl.answer)
        expl.verifications.append(ex.Verification(name="llm_narrative_numbers_grounded", passed=ok, detail=detail))
        if ok and text:
            expl.interpretation.insert(0, text)
            expl.narrative_source = "llm_verified"

    def _finish(self, session_id, question, ctx, meta, plan, outcome, expl, table, chart, refs, eres, trace, message="") -> AskResponse:
        top, ents = _entities(table)
        summary = expl.answer[:240]
        new_ctx = ctxm.apply_plan(ctx, plan, question=question, summary=summary, top_entity=top, entities=ents)
        new_ctx.last_sql = plan.sql
        self.store.save_context(session_id, new_ctx)
        return AskResponse(request_id=meta.request_id, session_id=session_id, outcome=outcome, message=message,
                           question=question, resolved_question=plan.resolved_question or question, sql=plan.sql,
                           table=table, chart=chart, explanation=expl, context=new_ctx,
                           context_chips=ctxm.chips_from_context(new_ctx), metrics_used=refs, meta=meta,
                           suggestions=self._suggestions(new_ctx, plan))

    def _base(self, session_id, question, ctx, meta, plan, outcome, message, trace, *, refusal_category=None,
              clarification_question=None, suggestions=None, keep_sql=False) -> AskResponse:
        return AskResponse(request_id=meta.request_id, session_id=session_id, outcome=outcome, message=message,
                           question=question, resolved_question=plan.resolved_question or question,
                           sql=plan.sql if keep_sql else None, context=ctx, context_chips=ctxm.chips_from_context(ctx),
                           meta=meta, refusal_category=refusal_category, clarification_question=clarification_question,
                           suggestions=suggestions or [], metrics_used=self.dictionary.refs([m for m in plan.metrics if self.dictionary.get(m)]))

    def _fail(self, session_id, question, ctx, meta, outcome, message, trace, refusal_category=None) -> AskResponse:
        return AskResponse(request_id=meta.request_id, session_id=session_id, outcome=outcome, message=message,
                           question=question, context=ctx, context_chips=ctxm.chips_from_context(ctx), meta=meta,
                           refusal_category=refusal_category, suggestions=self._starter() if outcome in ("refused", "unsupported") else [])

    def _starter(self) -> list[str]:
        return ["What is net revenue by region?", "Show monthly net revenue for 2026", "Which category has the highest return rate?"]

    def _suggestions(self, ctx: ConversationContext, plan: SQLPlan) -> list[str]:
        """Deterministic follow-up ideas derived from the structured context (no LLM)."""
        out: list[str] = []
        if ctx.dimensions and "order_month" not in ctx.dimensions:
            out.append("Show this by month")
        if ctx.time_period and not ctx.comparison:
            out.append("Compare that with the previous year")
        if ctx.dimensions and not any(f.field == "category" for f in ctx.filters):
            out.append("What about only Electronics?")
        if ctx.last_top_entity:
            out.append(f"Show the top 3 products for {ctx.last_top_entity}")
        return out[:4] or self._starter()


def _ms(t0: float) -> float:
    return round((time.perf_counter() - t0) * 1000, 1)


def _metric_units(dictionary: BusinessDictionary, metric_ids: list[str]) -> dict[str, str]:
    units: dict[str, str] = {}
    for mid in metric_ids:
        m = dictionary.get(mid)
        if m:
            units[mid] = m.get("unit", "")
    return units


def _entities(table: ResultTable) -> tuple[Optional[str], list[str]]:
    """Top entity (argmax of the first metric over the first text column) for 'that region' style follow-ups."""
    label_i = next((i for i, c in enumerate(table.columns) if c.type == "text"), None)
    metric_i = next((i for i, c in enumerate(table.columns) if c.type in ("number", "currency", "percent")), None)
    if label_i is None or not table.rows:
        return None, []
    if metric_i is None:
        ents = [str(r[label_i]) for r in table.rows[:5] if r[label_i] is not None]
        return (ents[0] if ents else None), ents
    ranked = sorted((r for r in table.rows if r[metric_i] is not None and r[label_i] is not None),
                    key=lambda r: -float(r[metric_i]))
    ents = [str(r[label_i]) for r in ranked[:5]]
    return (ents[0] if ents else None), ents
