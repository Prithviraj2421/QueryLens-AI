"""End-to-end tests: HTTP API -> pipeline -> gateway -> store, with a scripted fake provider where needed."""
from __future__ import annotations

import hashlib
import os

import pytest
from fastapi.testclient import TestClient

from app.agent.factory import build_services
from app.api.routes import build_router
from app.config import get_settings
from app.models.schemas import AskRequest, SQLPlan
from app.providers.base import ProviderError

H1 = {"X-Session-Id": "session-one-aaaa"}
H2 = {"X-Session-Id": "session-two-bbbb"}


class ScriptedProvider:
    """Stands in for an LLM: returns pre-set plans (or raises) so pipeline behaviour is testable offline."""
    name, model, mode = "scripted", "fake-model", "live_llm"

    def __init__(self, plans):
        self.plans = list(plans)
        self.calls = 0

    def plan(self, system, user):
        self.calls += 1
        p = self.plans.pop(0)
        if isinstance(p, Exception):
            raise p
        return p

    def complete_text(self, system, user):
        raise NotImplementedError


@pytest.fixture()
def svc(tmp_path):
    return build_services(mode="demo", app_db_path=tmp_path / "app.db")


@pytest.fixture()
def client(svc):
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(build_router(svc))
    return TestClient(app)


def ask(c, q, h=H1):
    r = c.post("/api/ask", json={"question": q}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_success_has_table_chart_explanation_and_audit(client):
    r = ask(client, "What is net revenue by region?")
    assert r["outcome"] == "success"
    assert r["table"]["row_count"] == 4 and r["chart"]["type"] in ("bar", "hbar")
    assert len(r["chart"]["data"]) == len(r["table"]["rows"])
    assert r["meta"]["validation"] == "passed" and r["sql"].lstrip().upper().startswith(("SELECT", "WITH"))
    assert all(v["passed"] for v in r["explanation"]["verifications"])
    log = client.get("/api/audit", headers=H1).json()
    assert log[0]["request_id"] == r["request_id"] and log[0]["validation_outcome"] == "passed"


def test_write_request_refused_recorded_and_db_unchanged(client, svc):
    before = hashlib.sha256(open(svc.settings.analytics_db_path, "rb").read()).hexdigest()
    r = ask(client, "delete all customers")
    assert r["outcome"] == "refused" and r["refusal_category"] == "write_operation" and r["sql"] is None
    rec = client.get("/api/audit", headers=H1).json()[0]
    assert rec["outcome"] == "refused" and rec["execution_status"] == "not_run"
    assert hashlib.sha256(open(svc.settings.analytics_db_path, "rb").read()).hexdigest() == before


def test_session_isolation_for_audit_and_context(client):
    ask(client, "What is net revenue by region?", H1)
    assert client.get("/api/audit", headers=H2).json() == []
    ctx2 = client.get("/api/context", headers=H2).json()["context"]
    assert ctx2["turn_count"] == 0
    rid = client.get("/api/audit", headers=H1).json()[0]["request_id"]
    assert client.get(f"/api/audit/{rid}", headers=H2).status_code == 404


def test_missing_or_bad_session_header(client):
    assert client.get("/api/audit").status_code == 400
    assert client.get("/api/audit", headers={"X-Session-Id": "x"}).status_code == 400


def test_followup_context_and_reset(client):
    ask(client, "Show net revenue by region in 2026")
    r = ask(client, "What about only Electronics?")
    assert "Electronics" in r["sql"] and "region" in r["sql"].lower()
    assert any(c["kind"] == "filter" for c in r["context_chips"])
    reset = client.post("/api/context/reset", headers=H1).json()
    assert reset["context"]["turn_count"] == 0 and reset["chips"] == []


def test_hostile_llm_sql_is_blocked_not_retried(svc):
    prov = ScriptedProvider([SQLPlan(status="sql", resolved_question="x", sql="DROP TABLE orders")])
    svc.agent.provider = prov
    r = svc.agent.ask("sess-hostile-1", AskRequest(question="How many orders were placed?"))
    assert r.outcome == "refused" and r.refusal_category in ("ddl", "write_operation")
    assert prov.calls == 1                      # security refusals are never "corrected" by a retry
    assert r.meta.validation == "blocked"


def test_hallucinated_table_gets_one_correction_then_unsupported(svc):
    bad = SQLPlan(status="sql", resolved_question="x", sql="SELECT * FROM employee_salaries")
    svc.agent.provider = ScriptedProvider([bad, bad])
    r = svc.agent.ask("sess-halluc-1", AskRequest(question="Show employee salaries by department"))
    assert r.outcome == "unsupported" and svc.agent.provider.calls == 2


def test_bounded_correction_succeeds(svc):
    bad = SQLPlan(status="sql", resolved_question="x", sql="SELECT nope FROM customers")
    good = SQLPlan(status="sql", resolved_question="x", sql="SELECT COUNT(*) AS n FROM customers", intent="kpi")
    svc.agent.provider = ScriptedProvider([bad, good])
    r = svc.agent.ask("sess-correct-1", AskRequest(question="How many customers?"))
    assert r.outcome == "success" and r.meta.attempts == 2 and r.table.rows == [[500]]


@pytest.mark.parametrize("kind,expected", [("quota", "provider_failure"), ("invalid_response", "provider_failure")])
def test_provider_failures_are_explicit(svc, kind, expected):
    svc.agent.provider = ScriptedProvider([ProviderError(kind, "boom")])
    r = svc.agent.ask("sess-prov-1", AskRequest(question="How many customers?"))
    assert r.outcome == expected and r.sql is None and "nothing was run" in r.message.lower()


def test_empty_result_is_not_zero(svc):
    plan = SQLPlan(status="sql", resolved_question="x", sql="SELECT region FROM v_sales_lines WHERE order_year = 1999")
    svc.agent.provider = ScriptedProvider([plan])
    r = svc.agent.ask("sess-empty-1", AskRequest(question="Revenue in 1999?"))
    assert r.outcome == "empty_result" and r.table.row_count == 0 and "not a value of zero" in r.explanation.answer


def test_timeout_outcome(svc):
    sql = ("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c WHERE x < 1000000000000) SELECT COUNT(*) FROM c")
    svc.agent.gateway._executor.timeout_s = 0.5
    svc.agent.provider = ScriptedProvider([SQLPlan(status="sql", resolved_question="x", sql=sql)])
    r = svc.agent.ask("sess-timeout-1", AskRequest(question="count to a trillion"))
    assert r.outcome == "timeout" and r.meta.duration_ms < 2500


def test_truncation_disclosed(svc):
    svc.agent.provider = ScriptedProvider([SQLPlan(status="sql", resolved_question="x", sql="SELECT order_item_id FROM order_items")])
    r = svc.agent.ask("sess-trunc-1", AskRequest(question="list all order items"))
    assert r.outcome == "success" and r.table.truncated and len(r.table.rows) == 500
    assert any("truncated" in c.lower() for c in r.explanation.caveats)


def test_saved_questions_schedules_digests_isolated(client):
    s = client.post("/api/saved", json={"question": "What is net revenue by region?"}, headers=H1).json()
    assert client.get("/api/saved", headers=H2).json() == []
    run = client.post(f"/api/saved/{s['id']}/run", headers=H1).json()
    assert run["outcome"] == "success"
    assert client.post(f"/api/saved/{s['id']}/run", headers=H2).status_code == 404
    sch = client.post("/api/schedules", json={"saved_question_id": s["id"], "frequency": "weekly"}, headers=H1).json()
    d = client.post(f"/api/schedules/{sch['id']}/run", headers=H1).json()
    assert d["simulated"] is True and d["outcome"] == "success"
    assert client.get("/api/digests", headers=H2).json() == []


def test_schema_metrics_preview_and_evaluation_endpoints(client):
    assert client.get("/api/schema").json()["tables"]
    assert client.get("/api/metrics").json()["metrics"]
    assert client.get("/api/schema/preview/customers").status_code == 200
    assert client.get("/api/schema/preview/sqlite_master").status_code == 404
    assert "available" in client.get("/api/evaluation").json()


def test_question_length_validation(client):
    r = client.post("/api/ask", json={"question": "x" * 501}, headers=H1)
    assert r.status_code == 422


# ---- request size cap and labelled fallback --------------------------------------------------
def _app(tmp_path):
    from app.main import create_app
    os.environ["APP_DB_PATH"] = str(tmp_path / "a.db")
    return TestClient(create_app("demo"))


def test_body_cap_enforced_on_actual_bytes_even_when_chunked(tmp_path):
    c = _app(tmp_path)

    def chunks():                                   # generator body => chunked transfer, no Content-Length
        for _ in range(40):
            yield b'{"question":"' + b"x" * 1000
    r = c.post("/api/ask", content=chunks(), headers={**H1, "Content-Type": "application/json"})
    assert r.status_code == 413
    assert c.post("/api/ask", content=b"{}", headers={**H1, "Content-Length": "abc", "Content-Type": "application/json"}).status_code in (400, 422)
    assert c.post("/api/ask", json={"question": "How many customers are registered?"}, headers=H1).status_code == 200


def test_invalid_audit_status_is_422_not_500(client):
    assert client.get("/api/audit?status=x%27%20OR%20%271%27=%271", headers=H1).status_code == 422


def test_quota_failure_falls_back_with_explicit_label(svc):
    from app.providers.demo import DemoRulesPlanner
    svc.agent.provider = ScriptedProvider([ProviderError("quota", "429")])
    svc.agent.fallback = DemoRulesPlanner(svc.dictionary, svc.settings.analytics_db_path)
    r = svc.agent.ask("sess-fallback-1", AskRequest(question="What is net revenue by region?"))
    assert r.outcome == "success" and r.meta.execution_mode == "demo_rules"
    assert r.meta.fallback_note and "NOT by the LLM" in r.meta.fallback_note and r.meta.model is None
    assert svc.store.list_audit("sess-fallback-1")[0].execution_mode == "demo_rules"


def test_no_fallback_when_disabled(svc):
    svc.agent.provider = ScriptedProvider([ProviderError("quota", "429")])
    svc.agent.fallback = None
    assert svc.agent.ask("sess-fallback-2", AskRequest(question="How many customers?")).outcome == "provider_failure"
