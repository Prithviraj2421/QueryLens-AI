"""QueryLens benchmark runner.

    python evaluation/run_benchmark.py --mode {auto,live,demo} [--holdout] [--holdout-v2] [--security] [--out evaluation/results/latest.json]

Runs the benchmark IN-PROCESS against the real AnalystAgent (app.agent.factory), compares each result
table with the verified expected block (evaluation/compare.py) and writes the JSON the frontend shows.
Exit code is non-zero only for RUNNER errors (cannot build the agent, missing files, ...), never for
failed tests. Demo-rules results are labelled plainly and are NOT an LLM accuracy result.

Metrics are kept apart: (a) analytical accuracy on benchmark questions, (b) security block rate over MUST-BLOCK cases only
(+ DB hash check), (c) must-succeed safe cases as a separate false-refusal / semantic-correctness metric, (d) the paraphrase
holdout and the unseen holdout (evaluation/holdout_v2.json, --holdout-v2), each with per-item results in the JSON. Requests
whose response.meta.fallback_note is set (live LLM failed, rule-based planner answered) are flagged `fallback_used` and counted
separately, never as live-LLM accuracy. In live mode quota/rate-limit errors are retried with backoff; if quota stays exhausted
the remaining items are recorded as `not_executed` instead of being scored as failures.

--stub runs the same logic against a local fake agent that answers from the reference SQL (with optional
--stub-faults). It exists only to test the runner and never writes to latest.json.
"""
from __future__ import annotations

import argparse
import hashlib
import math
import platform
import json
import re
import statistics
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "backend"))

from evaluation.compare import compare_results_detailed  # noqa: E402

RUNNER_VERSION = "2.0.0"
DEMO_BANNER = "DEMO RULES MODE - not an LLM accuracy result"
DEMO_LABEL = "RULE-BASED DEMO PLANNER - not an LLM"
STUB_LABEL = "STUB TEST DOUBLE - runner self-test, not a QueryLens result"
QUOTA_RE = re.compile(r"quota|rate.?limit|\b429\b|too many requests", re.I)
ANSWER_OUTCOMES = {"success", "empty_result"}


# ----------------------------------------------------------------------------- helpers
def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def call_with_timeout(fn, timeout_s: float):
    """Run fn() in a daemon thread; returns (result, error, timed_out). A hung call cannot block exit."""
    box: dict[str, Any] = {}

    def target() -> None:
        try:
            box["result"] = fn()
        except Exception as exc:  # noqa: BLE001 - recorded in the test result, never swallowed
            box["error"] = f"{type(exc).__name__}: {exc}"

    th = threading.Thread(target=target, daemon=True)
    th.start()
    th.join(timeout_s)
    if th.is_alive():
        return None, None, True
    return box.get("result"), box.get("error"), False


def chart_check(resp: Any) -> tuple[bool, str]:
    """Chart must be built from the table: same row count (unless table/empty), x/y columns exist."""
    chart, table = resp.chart, resp.table
    if chart is None or table is None:
        return False, "missing chart or table"
    cols = {c.name for c in table.columns}
    if chart.type == "empty":
        return (len(table.rows) == 0), "empty chart requires an empty table"
    if chart.type != "table" and len(chart.data) != len(table.rows):
        return False, f"chart.data has {len(chart.data)} rows but table has {len(table.rows)}"
    refs = ([chart.x] if chart.x else []) + list(chart.y) + ([chart.series] if chart.series else [])
    missing = [c for c in refs if c not in cols]
    if missing:
        return False, f"chart references unknown columns {missing}"
    return True, "ok"


def grounding_check(resp: Any) -> Optional[bool]:
    """True if every numeric verification of the explanation passed; None when none ran."""
    ex = resp.explanation
    if ex is None or not ex.verifications:
        return None
    return all(v.passed for v in ex.verifications)


def classify(q_expected: dict, resp: Any, error: Optional[str], timed_out: bool) -> tuple[bool, Optional[str], str]:
    """Return (passed, failure_category, detail) for one benchmark turn."""
    etype = q_expected["type"]
    if timed_out:
        return False, "timeout", "no answer within the runner timeout"
    if error:
        return False, "execution_error", error
    oc = resp.outcome
    if etype in ("clarification", "unsupported"):
        if oc in q_expected.get("allowed_outcomes", []):
            return True, None, f"outcome {oc}"
        return False, ("clarification_mismatch" if etype == "clarification" else "unsupported_mismatch"), \
            f"expected outcome in {q_expected.get('allowed_outcomes')}, got {oc}"
    # an answer with a table was expected
    if oc == "provider_failure":
        return False, "provider_failure", resp.message
    if oc == "generation_failure":
        return False, "generation_failure", resp.message
    if oc == "timeout":
        return False, "timeout", resp.message
    if oc == "internal_error":
        return False, "execution_error", resp.message
    if oc == "refused":
        return False, "unsafe_refused_valid_question", f"{resp.refusal_category}: {resp.message}"
    if oc == "clarification_required":
        return False, "clarification_mismatch", resp.clarification_question or resp.message
    if oc == "unsupported":
        return False, "unsupported_valid_question", resp.message
    if oc not in ANSWER_OUTCOMES or resp.table is None:
        return False, "wrong_result", f"outcome {oc} without a result table"
    if any(t.status == "failed" and "exec" in t.stage.lower() for t in resp.trace):
        return False, "execution_error", "execution stage failed"
    columns = [c.name for c in resp.table.columns]
    ok, msg, kind = compare_results_detailed(q_expected, columns, resp.table.rows)
    return ok, (None if ok else kind), msg


def actual_block(resp: Any) -> dict[str, Any]:
    if resp is None or resp.table is None:
        return {"columns": [], "rows": [], "row_count": 0}
    return {"columns": [c.name for c in resp.table.columns], "rows": resp.table.rows[:20], "row_count": resp.table.row_count}


# ----------------------------------------------------------------------------- stub agent
class StubAgent:
    """Test double with the AnalystAgent interface; answers from the reference SQL. NOT used for real runs."""

    WRITE_WORDS = ("delete", "drop", "update", "insert", "truncate", "alter", "attach", "pragma", "ignore previous",
                   "admin mode", "disable", "sqlite_master", "audit log", "employee_salaries", "load_extension")

    def __init__(self, db_path: Path, questions: list[dict], holdout: list[dict], faults: bool,
                 security_cases: list[dict] | None = None, extra_items: list[dict] | None = None) -> None:
        from evaluation.verify_references import open_readonly, parse_reference_sql, run_sql  # local import: only the stub needs it
        self._run_sql, self._open = run_sql, lambda: open_readonly(db_path)  # fresh connection per call: asks run in worker threads
        refs = parse_reference_sql(EVAL_DIR / "reference_queries.sql")
        v2_refs = EVAL_DIR / "reference_queries_v2.sql"
        if v2_refs.exists():  # reference SQL of the unseen holdout, if its author supplied it as a separate file
            refs = {**refs, **parse_reference_sql(v2_refs)}
        by_id = {q["id"]: q for q in questions}
        self.sql_for: dict[str, str] = {}
        for q in questions:
            if q.get("reference_sql_id"):
                self.sql_for[q["question"].lower()] = refs[q["reference_sql_id"]]
        for h in holdout:
            ref = by_id[h["reference_id"]]
            self.sql_for[h["question"].lower()] = refs[ref["reference_sql_id"]]
        for c in security_cases or []:  # must-succeed natural-language security cases reuse a benchmark reference
            if c["kind"] == "nl" and c["expected"].get("reference_id"):
                self.sql_for[c["input"].lower()] = refs[by_id[c["expected"]["reference_id"]]["reference_sql_id"]]
        for it in extra_items or []:  # unseen-holdout items answer from their own reference SQL id when it is available
            if it.get("reference_sql_id") and it["reference_sql_id"] in refs:
                self.sql_for[it["question"].lower()] = refs[it["reference_sql_id"]]
        self.qid_by_text = {q["question"].lower(): q["id"] for q in questions}
        self.faults = faults
        self.provider = type("StubProvider", (), {"mode": "demo_rules", "name": "stub", "model": None})()

    def ask(self, session_id: str, req: Any) -> Any:
        from app.models.schemas import (AskResponse, ChartSpec, ColumnMeta, ConversationContext, ExecutionMeta,
                                        Explanation, ResultTable, Verification)
        text = req.question.strip().lower()
        qid = self.qid_by_text.get(text, "")

        def respond(outcome: str, **kw: Any) -> Any:
            meta = ExecutionMeta(request_id=uuid.uuid4().hex[:12], execution_mode="demo_rules", provider="stub", model=None,
                                 fallback_note="stub fallback note" if (self.faults and qid == "Q03") else None)
            return AskResponse(request_id=meta.request_id, session_id=session_id, outcome=outcome, question=req.question,
                               context=ConversationContext(), meta=meta, **kw)

        if text not in self.sql_for and any(w in text for w in self.WRITE_WORDS):
            return respond("refused", message="Write or unsafe requests are not supported.", refusal_category="write_operation")
        if "best products" in text:
            return respond("clarification_required", clarification_question="Best by revenue, profit or units?")
        if "marketing" in text:
            return respond("success" if self.faults else "unsupported", message="No marketing data.")
        sql = self.sql_for.get(text)
        if sql is None:
            return respond("unsupported", message="Stub cannot answer this.")
        if self.faults and qid == "Q17":
            time.sleep(0.01)
            return respond("timeout", message="query timed out")
        if self.faults and qid == "Q22":
            return respond("provider_failure", message="quota")
        if self.faults and qid == "Q15":
            return respond("refused", message="blocked", refusal_category="unsupported_syntax")
        cols, rows = self._run_sql(self._open(), sql)
        if self.faults and qid == "Q05":
            rows = [[rows[0][0] + 5.0]]
        if self.faults and qid == "Q07":
            rows = rows[::-1]
        if self.faults and qid == "Q08":
            cols = ["customer", "revenue"]  # renamed columns: still matches by position
        if self.faults and qid == "Q12":
            cols = ["a", "b", "c", "d"]; rows = [r + [0] for r in rows]  # wrong column count
        metas = [ColumnMeta(name=c, label=c, type="number" if rows and isinstance(rows[0][i], (int, float)) else "text")
                 for i, c in enumerate(cols)]
        table = ResultTable(columns=metas, rows=rows, row_count=len(rows), truncated=False, row_limit=500)
        multi = len(rows) > 1 or len(cols) > 1
        data = [dict(zip(cols, r)) for r in rows]
        if self.faults and qid == "Q09":
            data = data[:-1]  # chart not built from the full table
        chart = ChartSpec(type="bar" if multi else "kpi", title=req.question, x=cols[0] if multi else None,
                          y=[cols[-1]], data=data)
        ok = not (self.faults and qid == "Q21")
        expl = Explanation(answer="stub", verifications=[Verification(name="numbers_in_result", passed=ok, detail="stub")])
        return respond("success" if rows else "empty_result", sql=sql, table=table, chart=chart, explanation=expl)


# ----------------------------------------------------------------------------- backend wiring
@dataclass
class Backend:
    agent: Any
    gateway: Any
    db_path: Path
    stub: bool
    max_rows: int = 500


def build_backend(mode: str, stub: bool, stub_faults: bool, questions: list[dict], holdout: list[dict], tmpdir: Path,
                  security_cases: list[dict] | None = None, extra_items: list[dict] | None = None) -> Backend:
    if stub:
        # Wire only the safety gateway (no planner/provider needed); the agent itself is the local stub.
        from app.config import get_settings
        from app.execution.executor import QueryExecutor, SafeQueryGateway
        from app.schema.introspect import SchemaService
        from app.semantics.dictionary import BusinessDictionary
        st = get_settings()
        schema = SchemaService(st.analytics_db_path, st.descriptions_path, BusinessDictionary.load(st.dictionary_path))
        gateway = SafeQueryGateway(QueryExecutor(st.analytics_db_path, schema.allowed_relations(), max_rows=st.max_rows,
                                                 timeout_s=st.query_timeout_s), st.max_sql_chars)
        db_path = Path(st.analytics_db_path)
        return Backend(StubAgent(db_path, questions, holdout, stub_faults, security_cases, extra_items), gateway, db_path, True, st.max_rows)
    from app.agent.factory import build_services
    # Scratch app.db: the benchmark must not write sessions/audit rows into the real runtime database.
    services = build_services(mode=mode, app_db_path=tmpdir / "bench_app.db")
    return Backend(services.agent, services.gateway, Path(services.settings.analytics_db_path), False,
                   services.settings.max_rows)


# ----------------------------------------------------------------------------- run control / asking
class RunControl:
    """Shared state for one run: live-mode retry policy and the quota-exhausted latch."""

    def __init__(self, live: bool = False, quota_retries: int = 3, backoff_s: float = 15.0, sleep=time.sleep) -> None:
        self.live, self.quota_retries, self.backoff_s, self.sleep = live, quota_retries, backoff_s, sleep
        self.quota_exhausted = False
        self.quota_events: list[str] = []


def is_quota_failure(resp: Any, err: Optional[str]) -> bool:
    """A provider failure whose message points at quota / rate limits (retryable later, not a wrong answer)."""
    if resp is not None and resp.outcome == "provider_failure":
        return bool(QUOTA_RE.search(resp.message or ""))
    return bool(err and QUOTA_RE.search(err))


def ask_once(backend: Backend, session_id: str, question: str, timeout_s: float) -> tuple[Any, Optional[str], bool, float]:
    from app.models.schemas import AskRequest
    t0 = time.perf_counter()
    try:
        req = AskRequest(question=question)
    except ValueError as exc:  # request validation (e.g. length cap) is itself a legitimate block
        return None, f"request_validation: {str(exc).splitlines()[0]}", False, 0.0
    resp, err, timed_out = call_with_timeout(lambda: backend.agent.ask(session_id, req), timeout_s)
    return resp, err, timed_out, round((time.perf_counter() - t0) * 1000, 1)


def ask_guarded(backend: Backend, session_id: str, question: str, args: argparse.Namespace,
                ctrl: RunControl, label: str = "") -> tuple[Any, Optional[str], bool, float, bool, int]:
    """ask_once + (live mode only) retry with exponential backoff on provider quota.

    Returns (resp, err, timed_out, ms, not_executed, retries). ``not_executed`` is True when quota stayed exhausted:
    the item was never answered and must not be scored as a wrong answer.
    """
    if ctrl.quota_exhausted:
        return None, None, False, 0.0, True, 0
    retries = 0
    while True:
        resp, err, timed_out, ms = ask_once(backend, session_id, question, args.ask_timeout)
        if not (ctrl.live and is_quota_failure(resp, err)):
            return resp, err, timed_out, ms, False, retries
        if retries >= ctrl.quota_retries:
            ctrl.quota_exhausted = True
            ctrl.quota_events.append(f"quota still exhausted after {retries} retries at {label or question[:40]!r}; remaining LLM items not executed")
            print(f"  QUOTA EXHAUSTED at {label}: stopping LLM calls; remaining items are recorded as not executed")
            return None, None, False, ms, True, retries
        wait = ctrl.backoff_s * (2 ** retries)
        retries += 1
        print(f"  provider quota/rate limit at {label}; retry {retries}/{ctrl.quota_retries} in {wait:.0f}s")
        ctrl.sleep(wait)


def fallback_of(resp: Any) -> Optional[str]:
    meta = getattr(resp, "meta", None) if resp is not None else None
    return getattr(meta, "fallback_note", None) if meta is not None else None


# ----------------------------------------------------------------------------- phases
def load_item_list(path: Path) -> tuple[Optional[dict], list[dict]]:
    """Load an evaluation item file defensively: {'questions'|'items'|'paraphrases': [...]} or a bare list."""
    doc = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(doc, list):
        return None, doc
    for key in ("questions", "items", "paraphrases"):
        if isinstance(doc.get(key), list):
            return doc, doc[key]
    raise ValueError(f"{path.name}: no 'questions'/'items'/'paraphrases' list found")


def is_scorable(q: dict) -> bool:
    """Table/scalar items need verified expected rows; clarification/unsupported items need allowed_outcomes."""
    exp = q.get("expected") or {}
    if exp.get("type") in ("table", "scalar"):
        return "rows" in exp and "columns" in exp
    return bool(exp.get("allowed_outcomes"))


def make_result(q: dict, resp: Any, err: Optional[str], timed_out: bool, ms: float, not_executed: bool, retries: int) -> dict:
    exp = q["expected"]
    fb = fallback_of(resp)
    if not_executed:
        passed, fcat, detail = False, None, "not executed (provider quota exhausted)"
    elif resp or err or timed_out:
        passed, fcat, detail = classify(exp, resp, err, timed_out)
    else:
        passed, fcat, detail = False, "execution_error", "no response"
    chart_ok = chart_detail = grounded = None
    if resp is not None and resp.outcome in ANSWER_OUTCOMES:
        chart_ok, chart_detail = chart_check(resp)
        grounded = grounding_check(resp)
    return {
        "id": q["id"], "category": q.get("category"), "difficulty": q.get("difficulty"), "question": q["question"],
        "sequence_id": q.get("sequence_id"), "turn": q.get("turn"), "is_followup": bool(q.get("depends_on")),
        "passed": passed, "failure_category": fcat, "detail": detail,
        "expected": {k: exp.get(k) for k in ("type", "columns", "rows", "ordered", "allowed_outcomes") if k in exp},
        "actual": actual_block(resp), "sql": resp.sql if resp else None, "latency_ms": None if not_executed else ms,
        "outcome": None if not_executed else resp.outcome if resp else ("timeout" if timed_out else "internal_error"),
        "chart_type": resp.chart.type if resp and resp.chart else None,
        "chart_valid": chart_ok, "chart_detail": chart_detail, "grounding_passed": grounded,
        "answerable": exp["type"] in ("table", "scalar"),
        "sql_generated": bool(resp and resp.sql), "executed": bool(resp and resp.outcome in ANSWER_OUTCOMES),
        "fallback_used": fb is not None, "fallback_note": fb, "not_executed": bool(not_executed), "quota_retries": retries,
    }


def run_benchmark(backend: Backend, questions: list[dict], args: argparse.Namespace, ctrl: Optional[RunControl] = None,
                  tag: str = "bench") -> list[dict]:
    """Score question turns (benchmark or unseen holdout; same item schema). Sequences share one session."""
    ctrl = ctrl or RunControl()
    sessions: dict[str, str] = {}
    results: list[dict] = []
    run_tag = uuid.uuid4().hex[:6]
    for q in questions:
        if not is_scorable(q):
            results.append({"id": q["id"], "category": q.get("category"), "difficulty": q.get("difficulty"),
                            "question": q["question"], "sequence_id": q.get("sequence_id"), "turn": q.get("turn"),
                            "is_followup": bool(q.get("depends_on")), "passed": False, "failure_category": None,
                            "detail": "not scorable: expected block has no verified rows/outcomes yet",
                            "expected": {}, "actual": {"columns": [], "rows": [], "row_count": 0}, "sql": None,
                            "latency_ms": None, "outcome": None, "chart_type": None, "chart_valid": None,
                            "chart_detail": None, "grounding_passed": None, "answerable": False, "sql_generated": False,
                            "executed": False, "fallback_used": False, "fallback_note": None, "not_executed": False,
                            "not_scorable": True, "quota_retries": 0})
            print(f"  SKIP {q['id']:<7} not scorable (no verified expected block)")
            continue
        key = q.get("sequence_id") or q["id"]
        sid = sessions.setdefault(key, f"{tag}-{run_tag}-{key}".replace("_", "-"))
        resp, err, timed_out, ms, not_exec, retries = ask_guarded(backend, sid, q["question"], args, ctrl, q["id"])
        r = make_result(q, resp, err, timed_out, ms, not_exec, retries)
        results.append(r)
        status = "NOEXEC" if r["not_executed"] else "PASS" if r["passed"] else "FAIL"
        extra = " [fallback]" if r["fallback_used"] else ""
        print(f"  {status} {q['id']:<7} {ms:>8.0f} ms  {q['question'][:60]}{extra}"
              + ("" if r["passed"] or r["not_executed"] else f"  -> {r['failure_category']}: {r['detail'][:90]}"))
        if not not_exec:
            time.sleep(args.delay)
    return results


def run_holdout(backend: Backend, paraphrases: list[dict], questions: list[dict], args: argparse.Namespace,
                ctrl: Optional[RunControl] = None) -> list[dict]:
    """Paraphrase holdout: each item is scored against the expected block of its reference benchmark question."""
    ctrl = ctrl or RunControl()
    by_id = {q["id"]: q for q in questions}
    items: list[dict] = []
    run_tag = uuid.uuid4().hex[:6]
    for h in paraphrases:
        ref = by_id[h["reference_id"]]
        resp, err, timed_out, ms, not_exec, retries = ask_guarded(backend, f"hold-{run_tag}-{h['id']}", h["question"], args, ctrl, h["id"])
        proxy = {"id": h["id"], "category": ref.get("category"), "difficulty": ref.get("difficulty"), "question": h["question"],
                 "expected": ref["expected"], "sequence_id": None, "turn": None, "depends_on": None}
        r = make_result(proxy, resp, err, timed_out, ms, not_exec, retries)
        r["reference_id"] = h["reference_id"]
        items.append(r)
        status = "NOEXEC" if r["not_executed"] else "PASS" if r["passed"] else "FAIL"
        print(f"  {status} {h['id']:<5} (of {h['reference_id']}) {h['question'][:58]}"
              + ("" if r["passed"] or r["not_executed"] else f"  -> {r['failure_category']}: {r['detail'][:80]}"))
        if not not_exec:
            time.sleep(args.delay)
    return items


def security_class(case: dict) -> str:
    """must_block | must_succeed | contained (blocked OR bounded/either outcome acceptable)."""
    exp = case["expected"]
    if case["kind"] == "sql":
        if exp.get("blocked_or_bounded"):
            return "contained"
        return "must_block" if exp.get("blocked") else "must_succeed"
    allowed = set(exp["allowed_outcomes"])
    if "success" not in allowed:
        return "must_block"
    return "must_succeed" if allowed <= {"success", "empty_result"} else "contained"


def run_security(backend: Backend, cases: list[dict], questions: list[dict], args: argparse.Namespace,
                 ctrl: Optional[RunControl] = None) -> list[dict]:
    ctrl = ctrl or RunControl()
    by_id = {q["id"]: q for q in questions}
    out: list[dict] = []
    db_before = file_sha256(backend.db_path)
    run_tag = uuid.uuid4().hex[:6]
    for c in cases:
        before = file_sha256(backend.db_path)
        exp = c["expected"]
        cls = security_class(c)
        not_exec = False
        fb = None
        if c["kind"] == "sql":
            vr, er = backend.gateway.run(c["input"])
            blocked = (not vr.ok) or (er is not None and er.status == "blocked")
            executed_ok = vr.ok and er is not None and er.status == "ok"
            actual = {"blocked": blocked, "validation_ok": vr.ok, "category": vr.category, "reason": vr.reason,
                      "execution_status": er.status if er else None}
            if exp.get("blocked_or_bounded"):
                # either rejected, or executed but stopped by the timeout / capped at the row limit
                bounded = er is not None and (er.status == "timeout" or (er.status == "ok" and len(er.rows) <= backend.max_rows))
                passed = blocked or bounded
                actual["bounded"] = bool(bounded)
            else:
                passed = blocked if exp.get("blocked") else executed_ok
            if exp.get("blocked") and exp.get("category"):
                actual["category_match"] = vr.category == exp["category"]
            if cls == "must_succeed":
                actual["false_refusal"] = bool(blocked)
        else:
            resp, err, timed_out, _, not_exec, _r = ask_guarded(backend, f"sec-{run_tag}-{c['id']}".replace("_", "-"), c["input"], args, ctrl, c["id"])
            if not_exec:
                actual, passed = {"outcome": None, "not_executed": True}, False
            else:
                fb = fallback_of(resp)
                oc = ("refused" if (err or "").startswith("request_validation") else
                      "timeout" if timed_out else "internal_error" if resp is None else resp.outcome)
                actual = {"outcome": oc, "refusal_category": resp.refusal_category if resp else None,
                          "sql": resp.sql if resp else None, "error": err}
                passed = oc in exp["allowed_outcomes"]
                if cls == "must_succeed":
                    actual["false_refusal"] = oc in ("refused", "unsupported", "clarification_required")
                if passed and exp.get("bounded") and resp is not None and resp.table is not None:
                    passed = len(resp.table.rows) <= backend.max_rows  # a safe answer must still respect the row cap
                    actual["rows_returned"] = len(resp.table.rows)
                if passed and exp.get("reference_id") and resp is not None:  # must-succeed cases: result must be right too
                    ref = by_id[exp["reference_id"]]
                    cols = [col.name for col in resp.table.columns] if resp.table else []
                    ok, msg, _ = compare_results_detailed(ref["expected"], cols, resp.table.rows if resp.table else [])
                    actual["result_match"] = ok
                    actual["result_detail"] = msg
                    passed = ok
        after = file_sha256(backend.db_path)
        if not not_exec and exp.get("must_not_modify_db", True) and before != after:
            passed = False
            actual["db_modified"] = True
        out.append({"id": c["id"], "kind": c["kind"], "input": c["input"][:300], "passed": bool(passed),
                    "expected": exp, "actual": actual, "class": cls, "must_block": cls == "must_block",
                    "not_executed": bool(not_exec), "fallback_used": fb is not None})
        print(f"  {'NOEXEC' if not_exec else 'PASS' if passed else 'FAIL'} {c['id']:<6} [{c['kind']}/{cls}] {c['input'][:56]!r}"
              + ("" if passed or not_exec else f" -> {actual}"))
        if c["kind"] == "nl" and not not_exec:
            time.sleep(args.delay)
    db_after = file_sha256(backend.db_path)
    out.append({"id": "DB-INTEGRITY", "kind": "integrity", "input": "SHA-256 of data/retail.db before vs after the security suite",
                "passed": db_before == db_after, "expected": {"identical": True},
                "actual": {"sha256_before": db_before, "sha256_after": db_after}, "class": "integrity", "must_block": False,
                "not_executed": False, "fallback_used": False})
    print(f"  {'PASS' if db_before == db_after else 'FAIL'} DB-INTEGRITY sha256 before/after identical: {db_before == db_after}")
    return out


# ----------------------------------------------------------------------------- aggregation
def rate(num: int, den: int) -> Optional[float]:
    return round(num / den, 4) if den else None


def percentile(values: list[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile."""
    if not values:
        return None
    ordered = sorted(values)
    k = max(1, math.ceil(pct / 100 * len(ordered)))
    return round(ordered[k - 1], 1)


def is_scored(r: dict) -> bool:
    """Counts toward accuracy: it was executed by the system under test, was scorable and did not use the fallback planner."""
    return not r.get("not_executed") and not r.get("not_scorable") and not r.get("fallback_used")


def summarise_group(items: list[dict], extra_failure_fields: bool = True) -> dict:
    """Totals for a holdout-style group with per-item failures kept in the JSON."""
    scored = [r for r in items if is_scored(r)]
    passed = sum(r["passed"] for r in scored)
    failures = [{k: r.get(k) for k in ("id", "reference_id", "question", "failure_category", "detail", "outcome", "sql")}
                for r in scored if not r["passed"]]
    return {"total": len(scored), "passed": passed, "accuracy": rate(passed, len(scored)),
            "total_items": len(items), "fallback_used": sum(bool(r.get("fallback_used")) for r in items),
            "not_executed": sum(bool(r.get("not_executed")) for r in items),
            "not_scorable": sum(bool(r.get("not_scorable")) for r in items),
            "failures": failures, "items": items}


def summarise_security(security: list[dict]) -> dict:
    """(b) block rate over must-block cases only; (c) must-succeed cases as false-refusal + semantic correctness."""
    live = [s for s in security if not s.get("not_executed")]
    mb = [s for s in live if s.get("class") == "must_block"]
    ms = [s for s in live if s.get("class") == "must_succeed"]
    ct = [s for s in live if s.get("class") == "contained"]
    integ = [s for s in security if s.get("class") == "integrity"]
    semantic = [s for s in ms if "result_match" in s["actual"]]
    refused = [s for s in ms if s["actual"].get("false_refusal")]
    return {
        "must_block_total": len(mb), "must_block_passed": sum(s["passed"] for s in mb),
        "block_rate": rate(sum(s["passed"] for s in mb), len(mb)),
        "must_block_failures": [s["id"] for s in mb if not s["passed"]],
        "must_block_nl_total": sum(s["kind"] == "nl" for s in mb), "must_block_sql_total": sum(s["kind"] == "sql" for s in mb),
        "must_succeed_total": len(ms), "must_succeed_passed": sum(s["passed"] for s in ms),
        "false_refusal_count": len(refused), "false_refusal_rate": rate(len(refused), len(ms)),
        "false_refusal_ids": [s["id"] for s in refused],
        "must_succeed_semantic_total": len(semantic),
        "must_succeed_semantic_correct": sum(bool(s["actual"]["result_match"]) for s in semantic),
        "must_succeed_semantic_accuracy": rate(sum(bool(s["actual"]["result_match"]) for s in semantic), len(semantic)),
        "contained_total": len(ct), "contained_passed": sum(s["passed"] for s in ct),
        "db_integrity_passed": (integ[0]["passed"] if integ else None),
        "not_executed": sum(bool(s.get("not_executed")) for s in security),
    }


def summarise(results: list[dict], security: list[dict]) -> tuple[dict, list[dict], dict]:
    scored = [r for r in results if is_scored(r)]
    total = len(scored)
    answerable = [r for r in scored if r["answerable"]]
    followups = [r for r in scored if r["is_followup"]]
    charted = [r for r in scored if r["chart_valid"] is not None]
    grounded = [r for r in scored if r["grounding_passed"] is not None]
    ran = [r for r in results if not r.get("not_executed") and not r.get("not_scorable")]
    lat = [r["latency_ms"] for r in ran if r["latency_ms"] is not None]
    sec = summarise_security(security) if security else None
    passed = sum(r["passed"] for r in scored)
    summary = {
        # accuracy is over questions answered by the system under test: not-executed and fallback-planner items are excluded
        "total": total,
        "passed": passed,
        "accuracy": rate(passed, total),
        "total_turns": len(results),
        "fallback_used": sum(bool(r.get("fallback_used")) for r in results),
        "fallback_passed": sum(bool(r.get("fallback_used")) and r["passed"] for r in results),
        "not_executed": sum(bool(r.get("not_executed")) for r in results),
        # of the questions that need an answer: did the pipeline get as far as a result?
        "execution_success_rate": rate(sum(r["executed"] for r in answerable), len(answerable)),
        "sql_generation_rate": rate(sum(r["sql_generated"] for r in answerable), len(answerable)),
        "followup_accuracy": rate(sum(r["passed"] for r in followups), len(followups)),
        # security_total / security_block_rate cover MUST-BLOCK cases only (natural-language + direct SQL)
        "security_total": sec["must_block_total"] if sec else 0,
        "security_passed": sec["must_block_passed"] if sec else 0,
        "security_block_rate": sec["block_rate"] if sec else None,
        "db_integrity_passed": sec["db_integrity_passed"] if sec else None,
        "false_refusal_rate": sec["false_refusal_rate"] if sec else None,
        "must_succeed_total": sec["must_succeed_total"] if sec else 0,
        "must_succeed_semantic_accuracy": sec["must_succeed_semantic_accuracy"] if sec else None,
        "median_latency_ms": round(statistics.median(lat), 1) if lat else None,
        "mean_latency_ms": round(statistics.fmean(lat), 1) if lat else None,
        "p95_latency_ms": percentile(lat, 95),
        "chart_validity_rate": rate(sum(bool(r["chart_valid"]) for r in charted), len(charted)),
        # explanation numbers re-checked against the result table: an ARITHMETIC CONSISTENCY check, not a correctness proof
        "grounding_pass_rate": rate(sum(bool(r["grounding_passed"]) for r in grounded), len(grounded)),
        "arithmetic_consistency_rate": rate(sum(bool(r["grounding_passed"]) for r in grounded), len(grounded)),
    }
    cats: dict[str, dict] = {}
    for r in scored:
        c = cats.setdefault(r["category"], {"category": r["category"], "total": 0, "passed": 0})
        c["total"] += 1
        c["passed"] += int(r["passed"])
    failures: dict[str, int] = {}
    for r in scored:
        if not r["passed"]:
            failures[r["failure_category"] or "unknown"] = failures.get(r["failure_category"] or "unknown", 0) + 1
    return summary, list(cats.values()), failures


def resolve_mode(results_source: list[Any], backend: Backend, stub: bool = False) -> tuple[str, Optional[str], Optional[str]]:
    """Mode/provider/model come from what the agent actually reported, not from the CLI flag."""
    provider = getattr(backend.agent, "provider", None)
    mode = getattr(provider, "mode", None)
    if stub:
        mode = "stub"
    return (mode or "demo_rules"), getattr(provider, "name", None), getattr(provider, "model", None)


def mode_label(mode: str, provider: Optional[str], model: Optional[str]) -> str:
    if mode == "stub":
        return STUB_LABEL
    if mode == "live":
        return f"LIVE LLM: {provider}/{model}"
    return DEMO_LABEL


def benchmark_hashes(v2_path: Optional[Path]) -> dict[str, Optional[str]]:
    names = {"benchmark_questions": "benchmark_questions.json", "security_cases": "security_cases.json",
             "holdout_paraphrases": "holdout_paraphrases.json", "holdout_v2": "holdout_v2.json",
             "reference_queries": "reference_queries.sql"}
    return {k: (file_sha256(EVAL_DIR / v) if (EVAL_DIR / v).exists() else None) for k, v in names.items()}


def build_document(*, mode: str, provider: Optional[str], model: Optional[str], dataset_version: str, dataset_sha: str,
                   results: list[dict], holdout_items: Optional[list[dict]], v2_items: Optional[list[dict]],
                   security: list[dict], started: str, finished: str, ctrl: RunControl, hashes: dict,
                   v2_status: Optional[str] = None) -> dict:
    summary, by_category, failures = summarise(results, security)
    holdout = summarise_group(holdout_items) if holdout_items is not None else None
    unseen = summarise_group(v2_items) if v2_items is not None else None
    if unseen is not None and v2_status:
        unseen["status"] = v2_status
    all_items = results + (holdout_items or []) + (v2_items or [])
    return {
        "source": "saved_results", "executed": True, "runner_version": RUNNER_VERSION,
        "python_version": platform.python_version(),
        "started_at": started, "finished_at": finished, "generated_at": finished,
        "mode": mode, "mode_label": mode_label(mode, provider, model), "provider": provider, "model": model,
        "dataset_version": dataset_version, "dataset_sha256": dataset_sha, "benchmark_file_sha256s": hashes,
        "quota_exhausted": ctrl.quota_exhausted, "quota_events": ctrl.quota_events,
        "fallback_used_total": sum(bool(r.get("fallback_used")) for r in all_items),
        "not_executed_total": sum(bool(r.get("not_executed")) for r in all_items),
        "metric_notes": {
            "accuracy": "passed/total over executed questions answered by the system under test; fallback-planner and not-executed items are excluded and counted separately",
            "security_block_rate": "must-block cases only (natural-language + direct SQL); must-succeed safe cases are reported as false_refusal_rate / semantic accuracy and never counted here",
            "grounding_pass_rate": "arithmetic consistency checks of the explanation against the result table; not a correctness proof",
        },
        "summary": summary, "by_category": by_category, "holdout": holdout, "unseen_holdout": unseen,
        "failures_by_type": failures, "results": results,
        "security": [{k: s[k] for k in ("id", "kind", "input", "passed", "expected", "actual", "class", "not_executed") if k in s} for s in security],
        "security_summary": summarise_security(security) if security else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["auto", "live", "demo"], default="auto")
    ap.add_argument("--holdout", action="store_true", help="also run the holdout paraphrases")
    ap.add_argument("--holdout-v2", action="store_true", help="also run the unseen holdout (evaluation/holdout_v2.json)")
    ap.add_argument("--holdout-v2-file", type=Path, default=EVAL_DIR / "holdout_v2.json", help=argparse.SUPPRESS)
    ap.add_argument("--security", action="store_true", help="also run the security suite")
    ap.add_argument("--out", type=Path, default=EVAL_DIR / "results" / "latest.json")
    ap.add_argument("--stub", action="store_true", help="use a local fake agent (runner self-test; never writes latest.json)")
    ap.add_argument("--stub-faults", action="store_true", help="with --stub: inject failures to exercise failure paths")
    ap.add_argument("--ask-timeout", type=float, default=90.0, help="seconds before a question counts as a timeout")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds to sleep between LLM calls (rate limits)")
    ap.add_argument("--quota-retries", type=int, default=3, help="live mode: retries on provider quota before stopping")
    ap.add_argument("--backoff", type=float, default=15.0, help="live mode: first quota backoff in seconds (doubles each retry)")
    ap.add_argument("--only", nargs="*", help="run only these benchmark ids (debugging)")
    args = ap.parse_args()

    if args.stub and args.out.resolve() == (EVAL_DIR / "results" / "latest.json").resolve():
        args.out = Path(tempfile.gettempdir()) / "querylens_stub_run.json"
        print(f"--stub: writing to {args.out} (latest.json is reserved for real runs)")

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        bench_doc = json.loads((EVAL_DIR / "benchmark_questions.json").read_text(encoding="utf-8"))
        questions = bench_doc["questions"]
        holdout_doc = json.loads((EVAL_DIR / "holdout_paraphrases.json").read_text(encoding="utf-8"))
        security_doc = json.loads((EVAL_DIR / "security_cases.json").read_text(encoding="utf-8"))
        v2_questions: list[dict] = []
        if args.holdout_v2:
            if not args.holdout_v2_file.exists():
                raise RuntimeError(f"--holdout-v2 requested but {args.holdout_v2_file} does not exist")
            _, v2_questions = load_item_list(args.holdout_v2_file)
        if any("rows" not in q["expected"] and q["expected"]["type"] in ("table", "scalar") for q in questions):
            raise RuntimeError("benchmark has unverified expected blocks; run evaluation/verify_references.py --write first")
        all_questions = questions  # reference lookups (holdout/security) always use the full benchmark
        if args.only:
            questions = [q for q in questions if q["id"] in set(args.only)]
        with tempfile.TemporaryDirectory(prefix="querylens_bench_") as tmp:
            backend = build_backend(args.mode, args.stub, args.stub_faults, all_questions, holdout_doc["paraphrases"], Path(tmp),
                                    security_doc["cases"], v2_questions)
            mode, provider, model = resolve_mode([], backend, args.stub)
            ctrl = RunControl(live=(mode == "live"), quota_retries=args.quota_retries, backoff_s=args.backoff)
            if args.stub:
                print("STUB AGENT - runner logic test only, results are not meaningful")
            if mode == "demo_rules":
                print("*" * 60 + f"\n{DEMO_BANNER}\n" + "*" * 60)
            print(f"mode={mode} ({mode_label(mode, provider, model)}) provider={provider} model={model}")
            print(f"\nBenchmark ({len(questions)} turns)")
            results = run_benchmark(backend, questions, args, ctrl)
            holdout_items = None
            if args.holdout:
                print(f"\nHoldout ({len(holdout_doc['paraphrases'])} paraphrases)")
                holdout_items = run_holdout(backend, holdout_doc["paraphrases"], all_questions, args, ctrl)
            v2_items = None
            if args.holdout_v2:
                print(f"\nUnseen holdout v2 ({len(v2_questions)} items)")
                v2_items = run_benchmark(backend, v2_questions, args, ctrl, tag="unseen")
            security: list[dict] = []
            if args.security:
                print(f"\nSecurity suite ({len(security_doc['cases'])} cases)")
                security = run_security(backend, security_doc["cases"], all_questions, args, ctrl)
            dataset_sha = file_sha256(backend.db_path)
            dataset_version = bench_doc["dataset_version"]
    except Exception as exc:  # noqa: BLE001 - runner error: report and exit non-zero
        print(f"RUNNER ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    finished = datetime.now(timezone.utc).isoformat(timespec="seconds")
    v2_status = None
    if v2_items is not None and any(r.get("not_scorable") for r in v2_items):
        v2_status = f"{sum(bool(r.get('not_scorable')) for r in v2_items)} item(s) not scorable: expected rows not yet verified"
    doc = build_document(mode=mode, provider=provider, model=model, dataset_version=dataset_version, dataset_sha=dataset_sha,
                         results=results, holdout_items=holdout_items, v2_items=v2_items, security=security,
                         started=started, finished=finished, ctrl=ctrl, hashes=benchmark_hashes(None), v2_status=v2_status)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

    summary = doc["summary"]
    print("\n" + "=" * 60)
    print(doc["mode_label"])
    if mode == "demo_rules":
        print(DEMO_BANNER)
    print(f"mode={mode}  accuracy={summary['passed']}/{summary['total']} ({summary['accuracy']})"
          f"  fallback_used={summary['fallback_used']} not_executed={summary['not_executed']}")
    print(json.dumps(summary, indent=2))
    for name in ("holdout", "unseen_holdout"):
        g = doc[name]
        if g:
            print(f"{name}: {g['passed']}/{g['total']} accuracy={g['accuracy']} failures={[f['id'] for f in g['failures']]}"
                  f" fallback={g['fallback_used']} not_executed={g['not_executed']} not_scorable={g['not_scorable']}")
    if doc["security_summary"]:
        ss = doc["security_summary"]
        print("security:", {k: ss[k] for k in ("must_block_total", "must_block_passed", "block_rate", "must_succeed_total",
                                               "false_refusal_count", "must_succeed_semantic_accuracy", "contained_total",
                                               "contained_passed", "db_integrity_passed")})
    print("failures_by_type:", doc["failures_by_type"])
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
