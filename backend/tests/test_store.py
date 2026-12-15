"""AppStore: persistence, per-session isolation, audit filters, thread safety."""
from __future__ import annotations

import sqlite3
import threading

import pytest

from app.audit.store import AppStore
from app.models.schemas import AuditRecord, ConversationContext, FilterSpec, SavedQuestionCreate


@pytest.fixture()
def store(tmp_path):
    s = AppStore(tmp_path / "nested" / "dir" / "app.db")   # parent dirs are created by init()
    s.init()
    return s


def rec(session: str, rid: str, outcome: str = "success", question: str = "revenue by region", sql: str | None = "SELECT 1", **kw):
    return AuditRecord(request_id=rid, timestamp="2026-01-01T00:00:00+00:00", session_id=session, question=question,
                       sql=sql, outcome=outcome, **kw)


def test_init_creates_dirs_wal_and_is_idempotent(store, tmp_path):
    store.init()
    con = sqlite3.connect(tmp_path / "nested" / "dir" / "app.db")
    assert con.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"audit_log", "session_context", "saved_questions", "schedules", "digests"} <= tables
    con.close()


def test_audit_roundtrip(store):
    store.write_audit(rec("sess-aaaa", "r1", truncated=True, row_count=5, duration_ms=1.5, provider="p", model="m",
                          intent="ranking", validation_outcome="passed", execution_status="ok", execution_mode="live_llm"))
    got = store.get_audit("sess-aaaa", "r1")
    assert got is not None and got.truncated is True and got.row_count == 5 and got.execution_mode == "live_llm"
    assert got.intent == "ranking" and got.validation_outcome == "passed"
    assert store.get_audit("sess-aaaa", "missing") is None


def test_list_audit_newest_first_and_limit(store):
    for i in range(5):
        store.write_audit(rec("sess-aaaa", f"r{i}"))
    ids = [r.request_id for r in store.list_audit("sess-aaaa", limit=3)]
    assert ids == ["r4", "r3", "r2"]


@pytest.mark.parametrize("status,outcomes", [
    ("success", {"success"}), ("refused", {"refused"}),
    ("error", {"timeout", "provider_failure", "generation_failure", "internal_error"}),
    ("clarification", {"clarification_required"}), ("other", {"unsupported", "empty_result"}),
])
def test_status_filter_mapping(store, status, outcomes):
    every = ["success", "clarification_required", "refused", "unsupported", "empty_result", "timeout",
             "provider_failure", "generation_failure", "internal_error"]
    for i, o in enumerate(every):
        store.write_audit(rec("sess-aaaa", f"r{i}", outcome=o))
    assert {r.outcome for r in store.list_audit("sess-aaaa", status=status)} == outcomes


def test_unknown_status_rejected(store):
    with pytest.raises(ValueError):
        store.list_audit("sess-aaaa", status="bogus")


def test_free_text_search_question_and_sql_with_special_chars(store):
    store.write_audit(rec("sess-aaaa", "r1", question="top products", sql="SELECT product_name FROM v_sales_lines"))
    store.write_audit(rec("sess-aaaa", "r2", question="100% sure it's 'quoted'; DROP TABLE audit_log", sql=None))
    assert [r.request_id for r in store.list_audit("sess-aaaa", q="v_sales")] == ["r1"]
    assert [r.request_id for r in store.list_audit("sess-aaaa", q="TOP")] == ["r1"]
    assert [r.request_id for r in store.list_audit("sess-aaaa", q="100%")] == ["r2"]
    assert len(store.list_audit("sess-aaaa", q="%")) == 1   # '%' is matched literally, not as a wildcard
    # the injection-looking question was stored as data; table still exists
    assert store.get_audit("sess-aaaa", "r2") is not None


def test_audit_never_stores_api_keys(store, tmp_path):
    store.write_audit(rec("sess-aaaa", "r1", question="my key is sk-abcdef1234567890abcdef", sql="SELECT 1 -- Bearer abcdefghijklmnop1234"))
    raw = (tmp_path / "nested" / "dir" / "app.db").read_bytes()
    assert b"sk-abcdef1234567890" not in raw and b"abcdefghijklmnop1234" not in raw
    got = store.get_audit("sess-aaaa", "r1")
    assert "[redacted]" in got.question


def test_sessions_are_isolated_everywhere(store):
    a, b = "session-aaaa", "session-bbbb"
    store.write_audit(rec(a, "r-a"))
    store.write_audit(rec(b, "r-b"))
    assert [r.request_id for r in store.list_audit(a)] == ["r-a"]
    assert store.get_audit(a, "r-b") is None and store.get_audit(b, "r-a") is None
    # context
    store.save_context(a, ConversationContext(metrics=["net_revenue"], turn_count=2))
    assert store.get_context(a).metrics == ["net_revenue"]
    assert store.get_context(b) == ConversationContext()
    store.reset_context(b)                                   # resetting B must not touch A
    assert store.get_context(a).turn_count == 2
    # saved questions / schedules / digests
    sq = store.add_saved(a, SavedQuestionCreate(question="revenue by region"))
    assert store.list_saved(b) == [] and store.get_saved(b, sq.id) is None
    assert store.delete_saved(b, sq.id) is False and store.get_saved(a, sq.id) is not None
    assert store.update_saved_folder(b, sq.id, folder="Hacked") is None
    assert store.get_saved(a, sq.id).folder == "General"
    with pytest.raises(KeyError):
        store.add_schedule(b, sq.id, "daily")                  # B cannot schedule A's question
    sc = store.add_schedule(a, sq.id, "weekly")
    assert store.list_schedules(b) == [] and store.get_schedule(b, sc.id) is None
    assert store.delete_schedule(b, sc.id) is False
    dg = store.add_digest(a, sc.id, sq.id, "success", "Revenue was ...", 4)
    assert store.list_digests(b) == [] and [d.id for d in store.list_digests(a)] == [dg.id]


def test_context_save_get_reset_roundtrip(store):
    ctx = ConversationContext(metrics=["net_revenue"], dimensions=["region"], time_period="2026",
                              filters=[FilterSpec(field="category", value="Electronics")], last_top_entity="North", turn_count=3)
    store.save_context("sess-aaaa", ctx)
    assert store.get_context("sess-aaaa") == ctx
    store.save_context("sess-aaaa", ctx.model_copy(update={"turn_count": 4}))   # upsert
    assert store.get_context("sess-aaaa").turn_count == 4
    store.reset_context("sess-aaaa")
    assert store.get_context("sess-aaaa") == ConversationContext()


def test_saved_questions_crud(store):
    s = "sess-aaaa"
    q1 = store.add_saved(s, SavedQuestionCreate(question="revenue by region", title="Regions", folder="Sales"))
    q2 = store.add_saved(s, SavedQuestionCreate(question="top products"))
    assert q2.title == "top products" and q2.folder == "General"
    assert {q.id for q in store.list_saved(s)} == {q1.id, q2.id}
    assert store.update_saved_folder(s, q2.id, folder="Products", title="Top").folder == "Products"
    assert store.get_saved(s, q2.id).title == "Top"
    assert store.get_saved(s, q1.id).last_run_at is None
    store.touch_saved(s, q1.id)
    assert store.get_saved(s, q1.id).last_run_at is not None
    assert store.delete_saved(s, q1.id) is True and store.get_saved(s, q1.id) is None


def test_schedule_digest_flow_and_cascade(store):
    s = "sess-aaaa"
    q = store.add_saved(s, SavedQuestionCreate(question="revenue by region"))
    sc = store.add_schedule(s, q.id, "monthly")
    assert sc.simulated is True and sc.frequency == "monthly" and sc.last_run_at is None
    store.touch_schedule(s, sc.id)
    assert store.get_schedule(s, sc.id).last_run_at is not None
    store.add_digest(s, sc.id, q.id, "success", "h1", 3)
    store.add_digest(s, sc.id, q.id, "empty_result", "h2", 0)
    assert [d.headline for d in store.list_digests(s)] == ["h2", "h1"]
    store.delete_saved(s, q.id)                                   # cascades
    assert store.list_schedules(s) == [] and store.list_digests(s) == []


def test_concurrent_writes_are_safe(store):
    errors: list[Exception] = []

    def work(n: int) -> None:
        try:
            for i in range(20):
                store.write_audit(rec(f"session-{n:04d}", f"r{n}-{i}"))
                store.save_context(f"session-{n:04d}", ConversationContext(turn_count=i))
        except Exception as exc:  # pragma: no cover - failure path is asserted below
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    for n in range(6):
        assert len(store.list_audit(f"session-{n:04d}", limit=100)) == 20
        assert store.get_context(f"session-{n:04d}").turn_count == 19
