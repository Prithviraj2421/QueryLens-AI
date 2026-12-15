"""Conversation-context manager: pure functions over the structured ``ConversationContext``.

The context is compact analytical memory (metric / dimension / period / filters / last top entity),
deliberately NOT a chat transcript, so it is cheap to send to a model and cannot smuggle
earlier user text back into a prompt as instructions.

Precedence rules (question > context), applied by the planner and by ``apply_plan``
  1. Whatever the current question states explicitly (a metric, a grouping, a period, a filter value,
     a comparison) wins over the context for THAT slot only; every slot the question does not mention is
     inherited from the context ("Show revenue by region" + "Only online orders" keeps net revenue and
     the region grouping and adds channel=online).
  2. A filter on a field the question names REPLACES the older filter on that field (never stacks);
     filters on other fields are kept. "also" widens a same-field filter instead of replacing it.
  3. "drop / remove / clear the filter(s)", "no filter", "all regions" ... clear the inherited filters
     (``clears_filters``); filters named in the same question are still applied.
  4. A question that brings its own metric AND grouping, or its own metric without leaning on the
     context (no pronoun / "only" / "and ..." cue), is a NEW topic: everything is replaced.
  5. Words like orders / customers / products used as the NOUN of a filter ("online orders",
     "premium customers", "electronics products") are not metrics when a context exists.
  6. "that region" = the single region currently filtered, else the top row of the previous ranking;
     "the lowest/best region" = the last/first entry of the most recent complete ranking of that
     dimension (``dimension_rankings``), so it still works after an intermediate turn.
  7. The comparison ("vs 2025") belongs to a single result and is never inherited.
  8. The context changes ONLY after a successfully answered turn. Clarify / unsupported / refused /
     failed turns never reach ``apply_plan`` (see the pipeline), so they cannot corrupt it. Contexts are
     stored per session id, so sessions are isolated.
"""
from __future__ import annotations

import json
import re

from app.models.schemas import ContextChip, ConversationContext, FilterSpec, SQLPlan

LAST_SQL_MAX_CHARS = 1500
MAX_ENTITY_CHIPS = 3

_FOLLOWUP_WORDS = re.compile(
    r"\b(that|those|it|them|this|these|same|now|previous|previously|compare|instead|also|only|"
    r"what about|how about|the best|the worst|the top one)\b", re.IGNORECASE)
_FOLLOWUP_START = re.compile(r"^\s*(and|how about|what about|then|but)\b", re.IGNORECASE)


def empty_context() -> ConversationContext:
    return ConversationContext()


_CLEAR_FILTERS_RE = re.compile(
    r"\b(?:drop|remove|clear|reset|ignore|without)\s+(?:the\s+|all\s+|any\s+|those\s+|these\s+)?filters?\b|\bno\s+filters?\b|"
    r"\ball\s+(?:regions|categories|channels|segments|products|stores|states)\b", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\bLIMIT\b", re.IGNORECASE)
_RANKING_MAX_ENTITIES = 5          # the pipeline keeps at most 5 entities per result
_NO_RANKING_DIMS = {"order_month", "order_quarter", "order_year", "customer_id"}


def clears_filters(question: str) -> bool:
    """Does the question ask to drop the inherited filters ("drop the filter", "all regions" ...)?"""
    return bool(_CLEAR_FILTERS_RE.search(question or ""))


def _rankings_after(prev: dict[str, list[str]], plan: SQLPlan, entities: list[str], fresh: bool) -> dict[str, list[str]]:
    """Remember the complete (unlimited, fewer than the entity cap) ranking of the leading dimension."""
    out = {} if fresh else {k: list(v) for k, v in prev.items()}
    dim = plan.dimensions[0] if plan.dimensions else None
    if dim and dim not in _NO_RANKING_DIMS:
        complete = bool(entities) and len(entities) < _RANKING_MAX_ENTITIES and not _LIMIT_RE.search(plan.sql or "")
        if complete:
            out[dim] = list(entities)
        else:
            out.pop(dim, None)          # a newer, partial ranking makes the older memory stale
    return out


def _merge_filters(old: list[FilterSpec], new: list[FilterSpec]) -> list[FilterSpec]:
    """Dedupe by field: a filter in the new plan replaces an older one on the same field."""
    merged: dict[str, FilterSpec] = {f.field: f for f in old}
    for f in new:
        merged[f.field] = f
    return list(merged.values())


def apply_plan(ctx: ConversationContext, plan: SQLPlan, question: str, summary: str | None,
               top_entity: str | None, entities: list[str]) -> ConversationContext:
    """Return the context after a successfully answered turn (input is not mutated).

    New topic (or empty context) => replace everything. Otherwise merge: metric/dimension/period are
    kept unless the plan names its own; filters are merged and de-duplicated per field. The
    comparison belongs to a single result, so it is taken from the plan only.
    """
    fresh = plan.is_new_topic or ctx.turn_count == 0
    if fresh:
        metrics, dims, period = list(plan.metrics), list(plan.dimensions), plan.time_period
        filters = _merge_filters([], plan.filters)
    else:
        metrics = list(plan.metrics) or list(ctx.metrics)
        dims = list(plan.dimensions) or list(ctx.dimensions)
        period = plan.time_period or ctx.time_period
        filters = _merge_filters([] if clears_filters(question) else ctx.filters, plan.filters)
    return ConversationContext(
        metrics=metrics, dimensions=dims, time_period=period, filters=filters,
        comparison=plan.comparison,
        entities=list(entities),
        last_question=question,
        last_resolved_question=plan.resolved_question or question,
        last_sql=plan.sql,
        last_summary=summary,
        last_top_entity=top_entity,
        assumptions=list(plan.assumptions),
        turn_count=ctx.turn_count + 1,
        dimension_rankings=_rankings_after(ctx.dimension_rankings, plan, entities, fresh),
    )


def _label(identifier: str) -> str:
    return identifier.replace("_", " ").strip().capitalize()


def chips_from_context(ctx: ConversationContext) -> list[ContextChip]:
    chips: list[ContextChip] = []
    chips += [ContextChip(kind="metric", label="Metric", value=_label(m)) for m in ctx.metrics]
    chips += [ContextChip(kind="dimension", label="By", value=_label(d)) for d in ctx.dimensions]
    if ctx.time_period:
        chips.append(ContextChip(kind="period", label="Period", value=ctx.time_period))
    chips += [ContextChip(kind="filter", label=_label(f.field), value=f.value) for f in ctx.filters]
    if ctx.comparison:
        chips.append(ContextChip(kind="comparison", label="Compare", value=ctx.comparison))
    chips += [ContextChip(kind="entity", label="Focus", value=e) for e in ctx.entities[:MAX_ENTITY_CHIPS]]
    return chips


def context_prompt(ctx: ConversationContext) -> str:
    """Compact JSON for the planner prompt. Empty context => a minimal object saying so."""
    if ctx.turn_count == 0 and not ctx.last_question:
        return json.dumps({"has_context": False}, separators=(",", ":"))
    sql = ctx.last_sql
    if sql and len(sql) > LAST_SQL_MAX_CHARS:
        sql = sql[:LAST_SQL_MAX_CHARS] + "...[truncated]"
    payload = {
        "has_context": True,
        "metrics": ctx.metrics,
        "dimensions": ctx.dimensions,
        "time_period": ctx.time_period,
        "filters": [f.model_dump() for f in ctx.filters],
        "comparison": ctx.comparison,
        "entities": ctx.entities,
        "last_resolved_question": ctx.last_resolved_question,
        "last_sql": sql,
        "last_top_entity": ctx.last_top_entity,
        "turn_count": ctx.turn_count,
    }
    if ctx.dimension_rankings:
        payload["dimension_rankings"] = ctx.dimension_rankings
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def looks_like_followup(question: str) -> bool:
    """Cheap heuristic: does the question lean on earlier context (pronouns / continuation words)?"""
    q = question.strip()
    return bool(q) and bool(_FOLLOWUP_START.match(q) or _FOLLOWUP_WORDS.search(q))
