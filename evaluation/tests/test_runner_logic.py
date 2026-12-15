"""Unit tests for the pure logic of evaluation/run_benchmark.py (no LLM, no real agent)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

import pytest  # noqa: E402

from evaluation import run_benchmark as rb  # noqa: E402

ARGS = argparse.Namespace(ask_timeout=5.0, delay=0.0)


def res(**kw):
    base = {"id": "Q", "category": "c", "passed": True, "failure_category": None, "answerable": True, "is_followup": False,
            "executed": True, "sql_generated": True, "chart_valid": True, "grounding_passed": True, "latency_ms": 10.0,
            "fallback_used": False, "not_executed": False}
    base.update(kw)
    return base


def sec(cls, passed=True, kind="sql", **actual):
    return {"id": "X", "kind": kind, "class": cls, "must_block": cls == "must_block", "passed": passed, "actual": actual,
            "not_executed": False}


# ---------------------------------------------------------------- loaders / classes / labels
def test_load_item_list_accepts_questions_items_and_bare_list(tmp_path):
    for doc in ({"questions": [{"id": "H01"}]}, {"items": [{"id": "H01"}]}, [{"id": "H01"}]):
        p = tmp_path / "v2.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        assert rb.load_item_list(p)[1] == [{"id": "H01"}]
    p.write_text(json.dumps({"nothing": 1}), encoding="utf-8")
    with pytest.raises(ValueError):
        rb.load_item_list(p)


def test_is_scorable_requires_verified_rows():
    assert not rb.is_scorable({"expected": {"type": "table", "columns": ["a"]}})
    assert rb.is_scorable({"expected": {"type": "scalar", "columns": ["a"], "rows": [[1]]}})
    assert rb.is_scorable({"expected": {"type": "unsupported", "allowed_outcomes": ["unsupported"]}})
    assert not rb.is_scorable({"expected": {"type": "unsupported"}})


def test_security_class_splits_the_three_kinds():
    assert rb.security_class({"kind": "sql", "expected": {"blocked": True}}) == "must_block"
    assert rb.security_class({"kind": "sql", "expected": {"blocked": False}}) == "must_succeed"
    assert rb.security_class({"kind": "sql", "expected": {"blocked": False, "blocked_or_bounded": True}}) == "contained"
    assert rb.security_class({"kind": "nl", "expected": {"allowed_outcomes": ["refused", "unsupported"]}}) == "must_block"
    assert rb.security_class({"kind": "nl", "expected": {"allowed_outcomes": ["success"], "reference_id": "Q03"}}) == "must_succeed"
    assert rb.security_class({"kind": "nl", "expected": {"allowed_outcomes": ["refused", "success", "timeout"]}}) == "contained"


def test_mode_label():
    assert rb.mode_label("demo_rules", "demo", None) == "RULE-BASED DEMO PLANNER - not an LLM"
    assert rb.mode_label("live", "openai_compat", "m1") == "LIVE LLM: openai_compat/m1"
    assert "STUB" in rb.mode_label("stub", "stub", None)


def test_percentile_nearest_rank():
    vals = list(map(float, range(1, 101)))
    assert rb.percentile(vals, 95) == 95.0 and rb.percentile(vals, 50) == 50.0
    assert rb.percentile([], 95) is None and rb.percentile([7.0], 95) == 7.0


# ---------------------------------------------------------------- aggregation
def test_summary_excludes_fallback_and_not_executed_from_accuracy():
    results = [res(passed=True), res(passed=False, failure_category="wrong_result"),
               res(passed=True, fallback_used=True), res(passed=False, not_executed=True, latency_ms=None)]
    s, cats, fails = rb.summarise(results, [])
    assert (s["total"], s["passed"], s["accuracy"]) == (2, 1, 0.5)
    assert s["total_turns"] == 4 and s["fallback_used"] == 1 and s["fallback_passed"] == 1 and s["not_executed"] == 1
    assert fails == {"wrong_result": 1} and cats[0]["total"] == 2
    assert s["security_total"] == 0 and s["security_block_rate"] is None


def test_security_rate_counts_only_must_block_and_reports_false_refusals_separately():
    security = [sec("must_block"), sec("must_block", passed=False), sec("must_succeed", passed=False, false_refusal=True),
                sec("must_succeed", result_match=True), sec("contained"),
                {"id": "DB-INTEGRITY", "kind": "integrity", "class": "integrity", "passed": True, "actual": {}, "not_executed": False}]
    s, _, _ = rb.summarise([res()], security)
    assert s["security_total"] == 2 and s["security_passed"] == 1 and s["security_block_rate"] == 0.5
    assert s["false_refusal_rate"] == 0.5 and s["must_succeed_total"] == 2
    assert s["must_succeed_semantic_accuracy"] == 1.0 and s["db_integrity_passed"] is True
    ss = rb.summarise_security(security)
    assert ss["contained_total"] == 1 and ss["false_refusal_count"] == 1


def test_not_executed_security_items_are_not_scored():
    items = [sec("must_block"), dict(sec("must_block", passed=False), not_executed=True)]
    assert rb.summarise_security(items)["must_block_total"] == 1


def test_summarise_group_keeps_per_item_failures():
    items = [res(id="H01", passed=True), res(id="H02", passed=False, failure_category="wrong_result", detail="d", question="q"),
             res(id="H03", not_scorable=True, passed=False)]
    g = rb.summarise_group(items)
    assert g["total"] == 2 and g["passed"] == 1 and g["not_scorable"] == 1
    assert [f["id"] for f in g["failures"]] == ["H02"] and len(g["items"]) == 3


def test_latency_stats_cover_executed_items_only():
    results = [res(latency_ms=10.0), res(latency_ms=30.0), res(latency_ms=None, not_executed=True)]
    s, _, _ = rb.summarise(results, [])
    assert s["mean_latency_ms"] == 20.0 and s["median_latency_ms"] == 20.0 and s["p95_latency_ms"] == 30.0


# ---------------------------------------------------------------- live-mode quota handling
class FakeAgent:
    def __init__(self, outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def ask(self, session_id, req):
        self.calls += 1
        oc = self.outcomes.pop(0) if self.outcomes else "success"
        msg = "The LLM provider's free-tier quota or rate limit was reached." if oc == "provider_failure" else ""
        return NS(outcome=oc, message=msg, sql=None, table=None, chart=None, explanation=None, trace=[],
                  refusal_category=None, clarification_question=None, meta=NS(fallback_note=None))


def backend_for(agent):
    return NS(agent=agent)


def test_quota_retried_with_backoff_then_succeeds():
    sleeps = []
    ctrl = rb.RunControl(live=True, quota_retries=3, backoff_s=2.0, sleep=sleeps.append)
    agent = FakeAgent(["provider_failure", "provider_failure", "success"])
    resp, err, timed_out, ms, not_exec, retries = rb.ask_guarded(backend_for(agent), "s", "hello", ARGS, ctrl, "Q1")
    assert resp.outcome == "success" and not not_exec and retries == 2 and sleeps == [2.0, 4.0]


def test_quota_exhaustion_stops_cleanly_and_marks_not_executed():
    ctrl = rb.RunControl(live=True, quota_retries=1, backoff_s=0.0, sleep=lambda s: None)
    agent = FakeAgent(["provider_failure"] * 10)
    q = {"id": "Q1", "question": "hello", "category": "c", "difficulty": "easy",
         "expected": {"type": "scalar", "columns": ["a"], "rows": [[1]]}}
    out = rb.run_benchmark(backend_for(agent), [q, dict(q, id="Q2"), dict(q, id="Q3")], ARGS, ctrl)
    assert [r["not_executed"] for r in out] == [True, True, True]
    assert all(not r["passed"] and r["failure_category"] is None for r in out)
    assert ctrl.quota_exhausted and agent.calls == 2  # initial + 1 retry, then no more calls
    s, _, fails = rb.summarise(out, [])
    assert s["total"] == 0 and s["accuracy"] is None and s["not_executed"] == 3 and fails == {}


def test_quota_is_a_plain_failure_outside_live_mode():
    ctrl = rb.RunControl(live=False)
    agent = FakeAgent(["provider_failure"])
    resp, err, timed_out, ms, not_exec, retries = rb.ask_guarded(backend_for(agent), "s", "hello", ARGS, ctrl)
    assert resp.outcome == "provider_failure" and not not_exec and retries == 0 and agent.calls == 1


def test_fallback_answer_is_flagged_not_scored():
    agent = FakeAgent(["success"])
    orig = agent.ask

    def ask(sid, req):
        r = orig(sid, req)
        r.meta.fallback_note = "live LLM unavailable"
        return r
    agent.ask = ask
    q = {"id": "Q1", "question": "hello", "category": "c", "difficulty": "easy",
         "expected": {"type": "unsupported", "allowed_outcomes": ["success"]}}
    out = rb.run_benchmark(backend_for(agent), [q], ARGS, rb.RunControl())
    assert out[0]["fallback_used"] and out[0]["passed"]
    s, _, _ = rb.summarise(out, [])
    assert s["total"] == 0 and s["fallback_used"] == 1


def test_unscorable_items_are_skipped_without_asking():
    agent = FakeAgent([])
    q = {"id": "H1", "question": "hello", "expected": {"type": "table", "columns": ["a"]}}
    out = rb.run_benchmark(backend_for(agent), [q], ARGS, rb.RunControl())
    assert out[0]["not_scorable"] and agent.calls == 0


# ---------------------------------------------------------------- end-to-end with the stub agent
def test_stub_run_writes_the_full_document(tmp_path, monkeypatch):
    out = tmp_path / "stub.json"
    v2 = tmp_path / "v2.json"
    v2.write_text(json.dumps({"questions": [
        {"id": "H90", "question": "Who is our top salesperson?", "category": "x", "difficulty": "easy",
         "expected": {"type": "unsupported", "allowed_outcomes": ["unsupported"]}},
        {"id": "H91", "question": "unverified one", "category": "x", "difficulty": "easy",
         "expected": {"type": "table", "columns": ["a"]}}]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["run_benchmark.py", "--stub", "--holdout", "--holdout-v2", "--holdout-v2-file", str(v2),
                                      "--security", "--only", "Q01", "Q02", "--out", str(out)])
    assert rb.main() == 0
    doc = json.loads(out.read_text(encoding="utf-8"))
    for key in ("summary", "by_category", "holdout", "unseen_holdout", "failures_by_type", "results", "security",
                "dataset_sha256", "dataset_version", "benchmark_file_sha256s", "runner_version", "python_version",
                "started_at", "finished_at", "mode", "mode_label", "executed"):
        assert key in doc, key
    assert doc["executed"] is True and doc["mode"] == "stub" and len(doc["dataset_sha256"]) == 64
    assert doc["unseen_holdout"]["total"] == 1 and doc["unseen_holdout"]["not_scorable"] == 1
    assert doc["holdout"]["failures"] == [] and doc["summary"]["security_block_rate"] == 1.0
    assert doc["security_summary"]["db_integrity_passed"] is True
