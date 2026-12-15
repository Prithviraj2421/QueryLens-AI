"""Conversation-context manager: pure functions over the structured ``ConversationContext``.

The context is compact analytical memory (metric / dimension / period / filters / last top entity),
deliberately NOT a chat transcript, so it is cheap to send to a model and cannot smuggle
earlier user text back into a prompt as instructions.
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
        filters = _merge_filters(ctx.filters, plan.filters)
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
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def looks_like_followup(question: str) -> bool:
    """Cheap heuristic: does the question lean on earlier context (pronouns / continuation words)?"""
    q = question.strip()
    return bool(q) and bool(_FOLLOWUP_START.match(q) or _FOLLOWUP_WORDS.search(q))
