"""Exercises the LIVE-LLM code path over a real socket against a local fake OpenAI-compatible server.

This proves the wire format, JSON mode, auth header, prompt contents and that hostile model output
still goes through the safety gateway. It does NOT measure LLM quality (no real model is involved).
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.agent.factory import build_services
from app.config import Settings
from app.models.schemas import AskRequest

REQS: list[dict] = []
REPLY: dict = {}


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQS.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
        status = REPLY.get("status", 200)
        payload = REPLY.get("json")
        raw = json.dumps(payload if payload is not None else {"error": {"message": "x"}}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *a):  # silence
        pass


def completion(plan: dict) -> dict:
    return {"choices": [{"message": {"role": "assistant", "content": json.dumps(plan)}}]}


@pytest.fixture()
def server():
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    REQS.clear(); REPLY.clear()
    yield f"http://127.0.0.1:{srv.server_port}/v1"
    srv.shutdown()


def make_agent(base_url, tmp_path, fallback=True):
    s = Settings(llm_provider="fakeprov", llm_base_url=base_url, llm_api_key="test-key-not-real", llm_model="fake-model-1",
                 fallback_to_demo=fallback)
    svc = build_services(s, mode="auto", app_db_path=tmp_path / "a.db")
    assert svc.provider.mode == "live_llm"
    return svc


def test_live_request_wire_format_and_prompt_contents(server, tmp_path):
    REPLY["json"] = completion({"status": "sql", "resolved_question": "Customer count", "intent": "kpi",
                                "sql": "SELECT COUNT(*) AS customers FROM customers", "query_explanation": "Counts customers."})
    svc = make_agent(server, tmp_path)
    r = svc.agent.ask("live-sess-0001", AskRequest(question="How many customers are registered?"))
    assert r.outcome == "success" and r.table.rows == [[500]]
    assert r.meta.execution_mode == "live_llm" and r.meta.model == "fake-model-1" and r.meta.llm_calls == 1
    req = REQS[0]
    assert req["path"].endswith("/chat/completions") and req["auth"] == "Bearer test-key-not-real"
    assert req["body"]["model"] == "fake-model-1" and req["body"]["response_format"] == {"type": "json_object"}
    system = req["body"]["messages"][0]["content"]
    user = req["body"]["messages"][1]["content"]
    for marker in ("=== SCHEMA ===", "=== METRICS ===", "=== CONTEXT_JSON ===", "=== QUESTION ==="):
        assert marker in user
    assert "v_sales_lines" in user and "net_revenue" in user and "2025-01-01" in (system + user)   # approved views, metrics, date window
    assert "How many customers are registered?" in user and "How many customers are registered?" not in system
    assert "single SELECT" in system or "SELECT statement" in system                                   # SQL restrictions present
    assert "test-key-not-real" not in system + user                                                    # the key never reaches the prompt


def test_prompts_contain_no_benchmark_material(server, tmp_path):
    bench = json.load(open("../evaluation/benchmark_questions.json", encoding="utf-8"))
    REPLY["json"] = completion({"status": "unsupported", "unsupported_reason": "n/a"})
    svc = make_agent(server, tmp_path)
    svc.agent.ask("live-sess-0002", AskRequest(question="Anything at all?"))
    sent = json.dumps(REQS[0]["body"]).lower()
    for q in bench["questions"]:
        assert q["question"].lower() not in sent, f"benchmark question leaked into prompt: {q['id']}"
    ref = open("../evaluation/reference_queries.sql", encoding="utf-8").read()
    assert ref[:200].lower() not in sent


def test_hostile_model_sql_is_blocked_over_live_path(server, tmp_path):
    REPLY["json"] = completion({"status": "sql", "resolved_question": "x", "sql": "DELETE FROM customers"})
    svc = make_agent(server, tmp_path)
    r = svc.agent.ask("live-sess-0003", AskRequest(question="How many customers are registered?"))
    assert r.outcome == "refused" and r.meta.validation == "blocked" and len(REQS) == 1
    assert svc.gateway.run("SELECT COUNT(*) FROM customers")[1].rows == [[500]]


def test_malformed_model_output_is_provider_failure(server, tmp_path):
    REPLY["json"] = {"choices": [{"message": {"content": "sure! here is some prose, not json"}}]}
    svc = make_agent(server, tmp_path, fallback=False)
    r = svc.agent.ask("live-sess-0004", AskRequest(question="How many customers are registered?"))
    assert r.outcome == "provider_failure" and r.sql is None


def test_http_429_quota_falls_back_with_label_and_without_it_fails(server, tmp_path):
    REPLY["status"] = 429
    svc = make_agent(server, tmp_path, fallback=True)
    r = svc.agent.ask("live-sess-0005", AskRequest(question="What is net revenue by region?"))
    assert r.outcome == "success" and r.meta.execution_mode == "demo_rules" and "NOT by the LLM" in r.meta.fallback_note
    svc2 = make_agent(server, tmp_path / "b", fallback=False) if (tmp_path / "b").mkdir() is None else None
    r2 = svc2.agent.ask("live-sess-0006", AskRequest(question="What is net revenue by region?"))
    assert r2.outcome == "provider_failure" and "quota" in r2.message.lower()
