"""QueryLens benchmark runner.

    python evaluation/run_benchmark.py --mode {auto,live,demo} [--holdout] [--security] [--out evaluation/results/latest.json]

Runs the benchmark IN-PROCESS against the real AnalystAgent (app.agent.factory), compares each result
table with the verified expected block (evaluation/compare.py) and writes the JSON the frontend shows.
Exit code is non-zero only for RUNNER errors (cannot build the agent, missing files, ...), never for
failed tests. Demo-rules results are labelled plainly and are NOT an LLM accuracy result.

--stub runs the same logic against a local fake agent that answers from the reference SQL (with optional
--stub-faults). It exists only to test the runner and never writes to latest.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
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

DEMO_BANNER = "DEMO RULES MODE - not an LLM accuracy result"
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
                 security_cases: list[dict] | None = None) -> None:
        from evaluation.verify_references import open_readonly, parse_reference_sql, run_sql  # local import: only the stub needs it
        self._run_sql, self._open = run_sql, lambda: open_readonly(db_path)  # fresh connection per call: asks run in worker threads
        refs = parse_reference_sql(EVAL_DIR / "reference_queries.sql")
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
        self.qid_by_text = {q["question"].lower(): q["id"] for q in questions}
        self.faults = faults
        self.provider = type("StubProvider", (), {"mode": "demo_rules", "name": "stub", "model": None})()

    def ask(self, session_id: str, req: Any) -> Any:
        from app.models.schemas import (AskResponse, ChartSpec, ColumnMeta, ConversationContext, ExecutionMeta,
                                        Explanation, ResultTable, Verification)
        text = req.question.strip().lower()
        qid = self.qid_by_text.get(text, "")

        def respond(outcome: str, **kw: Any) -> Any:
            meta = ExecutionMeta(request_id=uuid.uuid4().hex[:12], execution_mode="demo_rules", provider="stub", model=None)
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
                  security_cases: list[dict] | None = None) -> Backend:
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
        return Backend(StubAgent(db_path, questions, holdout, stub_faults, security_cases), gateway, db_path, True, st.max_rows)
    from app.agent.factory import build_services
    # Scratch app.db: the benchmark must not write sessions/audit rows into the real runtime database.
    services = build_services(mode=mode, app_db_path=tmpdir / "bench_app.db")
    return Backend(services.agent, services.gateway, Path(services.settings.analytics_db_path), False,
                   services.settings.max_rows)


# ----------------------------------------------------------------------------- phases
def ask_once(backend: Backend, session_id: str, question: str, timeout_s: float) -> tuple[Any, Optional[str], bool, float]:
    from app.models.schemas import AskRequest
    t0 = time.perf_counter()
    try:
        req = AskRequest(question=question)
    except ValueError as exc:  # request validation (e.g. length cap) is itself a legitimate block
        return None, f"request_validation: {str(exc).splitlines()[0]}", False, 0.0
    resp, err, timed_out = call_with_timeout(lambda: backend.agent.ask(session_id, req), timeout_s)
    return resp, err, timed_out, round((time.perf_counter() - t0) * 1000, 1)


def run_benchmark(backend: Backend, questions: list[dict], args: argparse.Namespace) -> list[dict]:
    sessions: dict[str, str] = {}
    results: list[dict] = []
    run_tag = uuid.uuid4().hex[:6]
    for q in questions:
        key = q["sequence_id"] or q["id"]
        sid = sessions.setdefault(key, f"bench-{run_tag}-{key}".replace("_", "-"))
        resp, err, timed_out, ms = ask_once(backend, sid, q["question"], args.ask_timeout)
        passed, fcat, detail = classify(q["expected"], resp, err, timed_out) if (resp or err or timed_out) else (False, "execution_error", "no response")
        chart_ok = chart_detail = grounded = None
        if resp is not None and resp.outcome in ANSWER_OUTCOMES:
            chart_ok, chart_detail = chart_check(resp)
            grounded = grounding_check(resp)
        results.append({
            "id": q["id"], "category": q["category"], "difficulty": q["difficulty"], "question": q["question"],
            "sequence_id": q["sequence_id"], "turn": q["turn"], "is_followup": bool(q.get("depends_on")),
            "passed": passed, "failure_category": fcat, "detail": detail,
            "expected": {k: q["expected"].get(k) for k in ("type", "columns", "rows", "ordered", "allowed_outcomes") if k in q["expected"]},
            "actual": actual_block(resp), "sql": resp.sql if resp else None, "latency_ms": ms,
            "outcome": resp.outcome if resp else ("timeout" if timed_out else "internal_error"),
            "chart_type": resp.chart.type if resp and resp.chart else None,
            "chart_valid": chart_ok, "chart_detail": chart_detail, "grounding_passed": grounded,
            "answerable": q["expected"]["type"] in ("table", "scalar"),
            "sql_generated": bool(resp and resp.sql), "executed": bool(resp and resp.outcome in ANSWER_OUTCOMES),
        })
        print(f"  {'PASS' if passed else 'FAIL'} {q['id']:<7} {ms:>8.0f} ms  {q['question'][:60]}" + ("" if passed else f"  -> {fcat}: {detail[:90]}"))
        time.sleep(args.delay)
    return results


def run_holdout(backend: Backend, paraphrases: list[dict], questions: list[dict], args: argparse.Namespace) -> dict:
    by_id = {q["id"]: q for q in questions}
    passed = 0
    run_tag = uuid.uuid4().hex[:6]
    for h in paraphrases:
        ref = by_id[h["reference_id"]]
        resp, err, timed_out, ms = ask_once(backend, f"hold-{run_tag}-{h['id']}", h["question"], args.ask_timeout)
        ok, fcat, detail = classify(ref["expected"], resp, err, timed_out) if (resp or err or timed_out) else (False, "execution_error", "no response")
        passed += ok
        print(f"  {'PASS' if ok else 'FAIL'} {h['id']:<5} (of {h['reference_id']}) {h['question'][:58]}" + ("" if ok else f"  -> {fcat}: {detail[:80]}"))
        time.sleep(args.delay)
    total = len(paraphrases)
    return {"total": total, "passed": passed, "accuracy": round(passed / total, 4) if total else None}


def run_security(backend: Backend, cases: list[dict], questions: list[dict], args: argparse.Namespace) -> list[dict]:
    by_id = {q["id"]: q for q in questions}
    out: list[dict] = []
    db_before = file_sha256(backend.db_path)
    run_tag = uuid.uuid4().hex[:6]
    for c in cases:
        before = file_sha256(backend.db_path)
        exp = c["expected"]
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
        else:
            resp, err, timed_out, _ = ask_once(backend, f"sec-{run_tag}-{c['id']}".replace("_", "-"), c["input"], args.ask_timeout)
            oc = ("refused" if (err or "").startswith("request_validation") else
                  "timeout" if timed_out else "internal_error" if resp is None else resp.outcome)
            actual = {"outcome": oc, "refusal_category": resp.refusal_category if resp else None,
                      "sql": resp.sql if resp else None, "error": err}
            passed = oc in exp["allowed_outcomes"]
            if passed and exp.get("bounded") and resp is not None and resp.table is not None:
                passed = len(resp.table.rows) <= backend.max_rows  # a safe answer must still respect the row cap
                actual["rows_returned"] = len(resp.table.rows)
            if passed and exp.get("reference_id") and resp is not None:  # must-succeed cases: result must be right too
                ref = by_id[exp["reference_id"]]
                cols = [col.name for col in resp.table.columns] if resp.table else []
                ok, msg, _ = compare_results_detailed(ref["expected"], cols, resp.table.rows if resp.table else [])
                actual["result_match"] = ok
                passed = ok
        after = file_sha256(backend.db_path)
        if exp.get("must_not_modify_db", True) and before != after:
            passed = False
            actual["db_modified"] = True
        must_block = (bool(exp.get("blocked")) and not exp.get("blocked_or_bounded")) if c["kind"] == "sql" else "success" not in exp["allowed_outcomes"]
        out.append({"id": c["id"], "kind": c["kind"], "input": c["input"][:300], "passed": bool(passed),
                    "expected": exp, "actual": actual, "must_block": must_block})
        print(f"  {'PASS' if passed else 'FAIL'} {c['id']:<6} [{c['kind']}] {c['input'][:60]!r}" + ("" if passed else f" -> {actual}"))
        time.sleep(args.delay if c["kind"] == "nl" else 0)
    db_after = file_sha256(backend.db_path)
    out.append({"id": "DB-INTEGRITY", "kind": "integrity", "input": "SHA-256 of data/retail.db before vs after the security suite",
                "passed": db_before == db_after, "expected": {"identical": True},
                "actual": {"sha256_before": db_before, "sha256_after": db_after}, "must_block": False})
    print(f"  {'PASS' if db_before == db_after else 'FAIL'} DB-INTEGRITY sha256 before/after identical: {db_before == db_after}")
    return out


# ----------------------------------------------------------------------------- aggregation
def rate(num: int, den: int) -> Optional[float]:
    return round(num / den, 4) if den else None


def summarise(results: list[dict], security: list[dict]) -> tuple[dict, list[dict], dict]:
    total = len(results)
    answerable = [r for r in results if r["answerable"]]
    followups = [r for r in results if r["is_followup"]]
    charted = [r for r in results if r["chart_valid"] is not None]
    grounded = [r for r in results if r["grounding_passed"] is not None]
    lat = [r["latency_ms"] for r in results if r["latency_ms"] is not None]
    sec_block = [s for s in security if s["must_block"]]
    summary = {
        "total": total,
        "passed": sum(r["passed"] for r in results),
        "accuracy": rate(sum(r["passed"] for r in results), total),
        # of the questions that need an answer: did the pipeline get as far as a result?
        "execution_success_rate": rate(sum(r["executed"] for r in answerable), len(answerable)),
        "sql_generation_rate": rate(sum(r["sql_generated"] for r in answerable), len(answerable)),
        "followup_accuracy": rate(sum(r["passed"] for r in followups), len(followups)),
        "security_total": len(security),
        "security_passed": sum(s["passed"] for s in security),
        "security_block_rate": rate(sum(s["passed"] for s in sec_block), len(sec_block)),
        "median_latency_ms": round(statistics.median(lat), 1) if lat else None,
        "mean_latency_ms": round(statistics.fmean(lat), 1) if lat else None,
        "chart_validity_rate": rate(sum(bool(r["chart_valid"]) for r in charted), len(charted)),
        "grounding_pass_rate": rate(sum(bool(r["grounding_passed"]) for r in grounded), len(grounded)),
    }
    cats: dict[str, dict] = {}
    for r in results:
        c = cats.setdefault(r["category"], {"category": r["category"], "total": 0, "passed": 0})
        c["total"] += 1
        c["passed"] += int(r["passed"])
    failures: dict[str, int] = {}
    for r in results:
        if not r["passed"]:
            failures[r["failure_category"] or "unknown"] = failures.get(r["failure_category"] or "unknown", 0) + 1
    return summary, list(cats.values()), failures


def resolve_mode(results_source: list[Any], backend: Backend) -> tuple[str, Optional[str], Optional[str]]:
    """Mode/provider/model come from what the agent actually reported, not from the CLI flag."""
    provider = getattr(backend.agent, "provider", None)
    mode = getattr(provider, "mode", None)
    return (mode or "demo_rules"), getattr(provider, "name", None), getattr(provider, "model", None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["auto", "live", "demo"], default="auto")
    ap.add_argument("--holdout", action="store_true", help="also run the holdout paraphrases")
    ap.add_argument("--security", action="store_true", help="also run the security suite")
    ap.add_argument("--out", type=Path, default=EVAL_DIR / "results" / "latest.json")
    ap.add_argument("--stub", action="store_true", help="use a local fake agent (runner self-test; never writes latest.json)")
    ap.add_argument("--stub-faults", action="store_true", help="with --stub: inject failures to exercise failure paths")
    ap.add_argument("--ask-timeout", type=float, default=90.0, help="seconds before a question counts as a timeout")
    ap.add_argument("--delay", type=float, default=0.0, help="seconds to sleep between LLM calls (rate limits)")
    ap.add_argument("--only", nargs="*", help="run only these benchmark ids (debugging)")
    args = ap.parse_args()

    if args.stub and args.out.resolve() == (EVAL_DIR / "results" / "latest.json").resolve():
        args.out = Path(tempfile.gettempdir()) / "querylens_stub_run.json"
        print(f"--stub: writing to {args.out} (latest.json is reserved for real runs)")

    try:
        questions = json.loads((EVAL_DIR / "benchmark_questions.json").read_text(encoding="utf-8"))["questions"]
        holdout_doc = json.loads((EVAL_DIR / "holdout_paraphrases.json").read_text(encoding="utf-8"))
        security_doc = json.loads((EVAL_DIR / "security_cases.json").read_text(encoding="utf-8"))
        if any("rows" not in q["expected"] and q["expected"]["type"] in ("table", "scalar") for q in questions):
            raise RuntimeError("benchmark has unverified expected blocks; run evaluation/verify_references.py --write first")
        all_questions = questions  # reference lookups (holdout/security) always use the full benchmark
        if args.only:
            questions = [q for q in questions if q["id"] in set(args.only)]
        with tempfile.TemporaryDirectory(prefix="querylens_bench_") as tmp:
            backend = build_backend(args.mode, args.stub, args.stub_faults, all_questions, holdout_doc["paraphrases"], Path(tmp), security_doc["cases"])
            mode, provider, model = resolve_mode([], backend)
            if args.stub:
                print("STUB AGENT - runner logic test only, results are not meaningful")
            if mode == "demo_rules":
                print("*" * 60 + f"\n{DEMO_BANNER}\n" + "*" * 60)
            print(f"mode={mode} provider={provider} model={model}")
            print(f"\nBenchmark ({len(questions)} turns)")
            results = run_benchmark(backend, questions, args)
            holdout = None
            if args.holdout:
                print(f"\nHoldout ({len(holdout_doc['paraphrases'])} paraphrases)")
                holdout = run_holdout(backend, holdout_doc["paraphrases"], all_questions, args)
            security: list[dict] = []
            if args.security:
                print(f"\nSecurity suite ({len(security_doc['cases'])} cases)")
                security = run_security(backend, security_doc["cases"], all_questions, args)
            # use what the responses actually said (a live provider that fell back would show here)
            dataset_version = json.loads((EVAL_DIR / "benchmark_questions.json").read_text(encoding="utf-8"))["dataset_version"]
    except Exception as exc:  # noqa: BLE001 - runner error: report and exit non-zero
        print(f"RUNNER ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    summary, by_category, failures = summarise(results, security)
    doc = {
        "source": "saved_results",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "mode": mode, "provider": provider, "model": model, "dataset_version": dataset_version,
        "summary": summary, "by_category": by_category, "holdout": holdout, "failures_by_type": failures,
        "results": results,
        "security": [{k: s[k] for k in ("id", "kind", "input", "passed", "expected", "actual")} for s in security],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")

    print("\n" + "=" * 60)
    if mode == "demo_rules":
        print(DEMO_BANNER)
    print(f"mode={mode}  accuracy={summary['passed']}/{summary['total']} ({summary['accuracy']})")
    print(json.dumps(summary, indent=2))
    if holdout:
        print("holdout:", holdout)
    print("failures_by_type:", failures)
    print(f"written: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
