"""Conversation-context manager: pure functions."""
from __future__ import annotations

import json

import pytest

from app.context.manager import (LAST_SQL_MAX_CHARS, apply_plan, chips_from_context, context_prompt, empty_context,
                                 looks_like_followup)
from app.models.schemas import ConversationContext, FilterSpec, SQLPlan


def plan(**kw) -> SQLPlan:
    base = dict(status="sql", resolved_question="Net revenue by region in 2026", metrics=["net_revenue"],
                dimensions=["region"], time_period="2026", sql="SELECT 1", is_new_topic=True)
    base.update(kw)
    return SQLPlan(**base)


def test_empty_context_is_blank():
    ctx = empty_context()
    assert ctx.turn_count == 0 and ctx.metrics == [] and ctx.last_sql is None
    assert chips_from_context(ctx) == []


def test_first_turn_replaces_and_records():
    ctx = apply_plan(empty_context(), plan(), "revenue by region in 2026", "North leads", "North", ["North", "West"])
    assert ctx.metrics == ["net_revenue"] and ctx.dimensions == ["region"] and ctx.time_period == "2026"
    assert ctx.last_question == "revenue by region in 2026" and ctx.last_resolved_question.startswith("Net revenue")
    assert ctx.last_top_entity == "North" and ctx.entities == ["North", "West"] and ctx.turn_count == 1
    assert ctx.last_summary == "North leads" and ctx.last_sql == "SELECT 1"


def test_followup_merges_and_keeps_unspecified_parts():
    c1 = apply_plan(empty_context(), plan(), "q1", None, "North", ["North"])
    follow = SQLPlan(status="sql", is_new_topic=False, filters=[FilterSpec(field="category", value="Electronics")], sql="SELECT 2")
    c2 = apply_plan(c1, follow, "only electronics", None, "North", ["North"])
    assert c2.metrics == ["net_revenue"] and c2.dimensions == ["region"] and c2.time_period == "2026"
    assert [(f.field, f.value) for f in c2.filters] == [("category", "Electronics")]
    assert c2.turn_count == 2


def test_followup_override_and_filter_dedupe_by_field():
    c1 = apply_plan(empty_context(), plan(filters=[FilterSpec(field="category", value="Electronics"),
                                                   FilterSpec(field="channel", value="online")]), "q", None, None, [])
    follow = SQLPlan(status="sql", is_new_topic=False, metrics=["gross_profit"], time_period="2025",
                     filters=[FilterSpec(field="category", value="Fashion")])
    c2 = apply_plan(c1, follow, "profit in 2025 for fashion", None, None, [])
    assert c2.metrics == ["gross_profit"] and c2.time_period == "2025" and c2.dimensions == ["region"]
    assert sorted((f.field, f.value) for f in c2.filters) == [("category", "Fashion"), ("channel", "online")]
    assert len(c2.filters) == 2


def test_new_topic_replaces_everything():
    c1 = apply_plan(empty_context(), plan(filters=[FilterSpec(field="category", value="Electronics")], comparison="vs 2025"), "q", None, "North", ["North"])
    new = SQLPlan(status="sql", is_new_topic=True, metrics=["return_rate"], dimensions=["category"], sql="SELECT 3")
    c2 = apply_plan(c1, new, "return rate by category", None, None, [])
    assert c2.metrics == ["return_rate"] and c2.dimensions == ["category"]
    assert c2.filters == [] and c2.time_period is None and c2.comparison is None and c2.entities == []
    assert c2.turn_count == 2


def test_apply_plan_does_not_mutate_input():
    c1 = apply_plan(empty_context(), plan(), "q", None, "North", ["North"])
    snapshot = c1.model_dump()
    apply_plan(c1, SQLPlan(status="sql", is_new_topic=False, metrics=["gross_profit"]), "q2", None, None, [])
    assert c1.model_dump() == snapshot


def test_chips():
    ctx = ConversationContext(metrics=["net_revenue"], dimensions=["order_month"], time_period="2026",
                              filters=[FilterSpec(field="customer_segment", value="Premium")], comparison="vs 2025",
                              entities=["North", "West", "South", "East"], turn_count=1)
    chips = chips_from_context(ctx)
    assert [(c.kind, c.value) for c in chips] == [
        ("metric", "Net revenue"), ("dimension", "Order month"), ("period", "2026"), ("filter", "Premium"),
        ("comparison", "vs 2025"), ("entity", "North"), ("entity", "West"), ("entity", "South")]
    assert chips[3].label == "Customer segment"


def test_reset_gives_no_chips_and_no_prompt_state():
    ctx = apply_plan(empty_context(), plan(), "q", None, "North", ["North"])
    assert chips_from_context(ctx)
    reset = empty_context()
    assert chips_from_context(reset) == [] and json.loads(context_prompt(reset)) == {"has_context": False}


def test_context_prompt_compact_json_and_truncation():
    long_sql = "SELECT " + "x, " * 1000 + "y FROM t"
    ctx = apply_plan(empty_context(), plan(sql=long_sql, filters=[FilterSpec(field="category", value="Electronics")]),
                     "q", None, "North", ["North"])
    text = context_prompt(ctx)
    data = json.loads(text)
    assert "\n" not in text and ": " not in text and ", " not in text.split('"last_sql"')[0]   # compact separators
    assert data["last_resolved_question"] == "Net revenue by region in 2026"
    assert data["last_top_entity"] == "North" and data["metrics"] == ["net_revenue"]
    assert data["filters"] == [{"field": "category", "op": "=", "value": "Electronics"}]
    assert len(data["last_sql"]) <= LAST_SQL_MAX_CHARS + len("...[truncated]") and data["last_sql"].endswith("[truncated]")
    assert "last_question" not in data           # structured state only, not chat history


@pytest.mark.parametrize("q", [
    "what about only electronics", "compare that with the previous year", "and for 2025?", "How about profit?",
    "now by month", "show them by region", "same for last year", "what about the best region", "also fashion",
    "revenue instead", "those products", "it by channel",
])
def test_looks_like_followup_true(q):
    assert looks_like_followup(q)


@pytest.mark.parametrize("q", ["revenue by region in 2026", "top 5 products by profit", "total orders in 2025", "average order value by channel", ""])
def test_looks_like_followup_false(q):
    assert not looks_like_followup(q)
