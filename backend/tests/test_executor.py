"""Tests for QueryExecutor / SafeQueryGateway against the real data/retail.db (read-only)."""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.execution.executor import ExecutionResult, QueryExecutor, SafeQueryGateway

REPO = Path(__file__).resolve().parents[2]
RETAIL_DB = REPO / "data" / "retail.db"
ALLOWED = {"customers", "stores", "products", "orders", "order_items", "payments", "returns",
           "v_sales_lines", "v_orders"}
VIEWS_ONLY = {"v_sales_lines", "v_orders"}


def make_executor(**kw) -> QueryExecutor:
    kw.setdefault("allowed_relations", ALLOWED)
    return QueryExecutor(RETAIL_DB, **kw)


def make_gateway(**kw) -> SafeQueryGateway:
    return SafeQueryGateway(make_executor(**kw), max_sql_chars=6000)


def test_db_exists() -> None:
    assert RETAIL_DB.exists()


# ------------------------------------------------------------------ happy paths
@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) AS n FROM orders",
    "SELECT o.order_id, c.customer_name FROM orders o JOIN customers c ON c.customer_id = o.customer_id LIMIT 5",
    "WITH m AS (SELECT order_month, SUM(net_revenue_inr) AS r FROM v_orders GROUP BY order_month) SELECT * FROM m ORDER BY order_month",
    "SELECT region, SUM(net_revenue_inr) AS revenue FROM v_sales_lines GROUP BY region ORDER BY revenue DESC",
    "SELECT order_id, net_revenue_inr, RANK() OVER (ORDER BY net_revenue_inr DESC) AS rk FROM v_orders LIMIT 10",
    "SELECT order_id, SUM(net_revenue_inr) OVER (ORDER BY order_id) FROM v_orders LIMIT 10",
    "SELECT * FROM orders WHERE customer_id IN (SELECT customer_id FROM customers WHERE segment = 'Premium') LIMIT 5",
    "SELECT segment AS x FROM customers UNION SELECT region FROM stores",
    "SELECT segment FROM customers INTERSECT SELECT segment FROM customers",
    "SELECT city FROM stores EXCEPT SELECT 'Mumbai'",
    "SELECT strftime('%Y', order_date) AS y, COUNT(*) FROM orders GROUP BY y",
    "SELECT * FROM v_sales_lines LIMIT 3",
    "SELECT * FROM v_orders LIMIT 3",
    "SELECT 1 AS one",
])
def test_valid_queries_validate_and_run(sql: str) -> None:
    validation, result = make_gateway().run(sql)
    assert validation.ok, (validation.category, validation.reason)
    assert result is not None and result.status == "ok", (result.error_category, result.error_message)
    assert result.columns and result.row_count == len(result.rows) >= 1
    assert result.duration_ms >= 0


def test_known_values_from_real_data() -> None:
    _, r = make_gateway().run("SELECT COUNT(*) FROM v_sales_lines")
    assert r is not None and r.status == "ok" and r.rows == [[4500]]
    _, r = make_gateway().run("SELECT COUNT(*) AS n, MIN(order_date) AS a, MAX(order_date) AS b FROM orders")
    assert r is not None and r.columns == ["n", "a", "b"]
    assert r.rows[0][1].startswith("2025-01")


def test_views_work_even_when_only_views_are_approved() -> None:
    """Reads on tables underneath an approved view must be authorised through the view."""
    gw = make_gateway(allowed_relations=VIEWS_ONLY)
    for sql in ("SELECT COUNT(*) FROM v_sales_lines", "SELECT * FROM v_orders LIMIT 2",
                "SELECT region, SUM(net_revenue_inr) FROM v_sales_lines GROUP BY region"):
        v, r = gw.run(sql)
        assert v.ok and r is not None and r.status == "ok", (sql, r)
    # ...but non-approved base-table COLUMNS stay unreadable.
    v, r = gw.run("SELECT customer_name FROM customers")
    assert not v.ok and v.category == "unapproved_relation" and r is None
    r = make_executor(allowed_relations=VIEWS_ONLY).execute("SELECT customer_name FROM customers")
    assert r.status == "blocked" and r.error_category == "authorizer_denied"


def test_date_functions_and_like_work_under_authorizer() -> None:
    _, r = make_gateway().run("SELECT date('now') IS NOT NULL, CURRENT_DATE IS NOT NULL, 'abc' LIKE 'A%', 'abc' GLOB 'a*'")
    assert r is not None and r.status == "ok" and r.rows == [[1, 1, 1, 1]]


def test_blob_and_special_values_are_json_safe() -> None:
    r = make_executor().execute("SELECT x'00ff' AS b, 1e999 AS inf")
    assert r.status == "ok"
    assert r.rows[0][0] == "<blob 2 bytes>" and r.rows[0][1] == "inf"


# ------------------------------------------------------------------ row cap
def test_row_cap_truncates_2000_rows_to_500() -> None:
    gw = make_gateway(max_rows=500)
    _, r = gw.run("WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 2000) SELECT n FROM c")
    assert r is not None and r.status == "ok"
    assert r.row_count == 500 and len(r.rows) == 500 and r.truncated is True
    assert r.rows[0] == [1] and r.rows[-1] == [500]


def test_row_cap_real_table_with_more_than_cap() -> None:
    _, r = make_gateway(max_rows=500).run("SELECT order_item_id FROM order_items LIMIT 2000")
    assert r is not None and r.row_count == 500 and r.truncated is True


def test_exactly_cap_rows_is_not_truncated() -> None:
    gw = make_gateway(max_rows=500)
    _, r = gw.run("SELECT order_item_id FROM order_items LIMIT 500")
    assert r is not None and r.row_count == 500 and r.truncated is False
    _, r = gw.run("SELECT order_item_id FROM order_items LIMIT 501")
    assert r is not None and r.row_count == 500 and r.truncated is True
    _, r = gw.run("SELECT order_item_id FROM order_items LIMIT 499")
    assert r is not None and r.row_count == 499 and r.truncated is False


def test_empty_result_is_ok_with_columns() -> None:
    _, r = make_gateway().run("SELECT order_id, channel FROM orders WHERE order_id = -1")
    assert r is not None and r.status == "ok" and r.rows == [] and r.row_count == 0
    assert r.columns == ["order_id", "channel"] and r.truncated is False


def test_trailing_line_comment_cannot_break_row_cap_wrapper() -> None:
    # Called directly on the executor (validator would strip the comment): the wrapper
    # must still close its parenthesis and apply LIMIT.
    r = make_executor(max_rows=3).execute("SELECT order_item_id FROM order_items -- trailing")
    assert r.status == "ok" and r.row_count == 3 and r.truncated is True


# ------------------------------------------------------------------ timeouts
def test_recursive_cte_timeout() -> None:
    gw = make_gateway(timeout_s=0.7)
    t0 = time.monotonic()
    v, r = gw.run("WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 1000000000000) SELECT COUNT(*) FROM c")
    elapsed = time.monotonic() - t0
    assert v.ok and r is not None
    assert r.status == "timeout" and r.error_category == "timeout"
    assert elapsed < 0.7 + 1.0, elapsed
    assert r.error_message and "time limit" in r.error_message
    assert r.rows == [] and r.row_count == 0


def test_cartesian_join_timeout() -> None:
    gw = make_gateway(timeout_s=0.7)
    t0 = time.monotonic()
    v, r = gw.run("SELECT COUNT(*) FROM order_items a, order_items b, order_items c, order_items d WHERE a.quantity + b.quantity + c.quantity + d.quantity > 3")
    elapsed = time.monotonic() - t0
    assert v.ok and r is not None
    assert r.status == "timeout" and r.error_category == "timeout"
    assert elapsed < 0.7 + 1.0, elapsed


def test_executor_usable_after_timeout() -> None:
    ex = make_executor(timeout_s=0.5)
    r1 = ex.execute("WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c) SELECT COUNT(*) FROM c")
    assert r1.status == "timeout"
    r2 = ex.execute("SELECT 1")
    assert r2.status == "ok" and r2.rows == [[1]]


# ------------------------------------------------------------------ safe errors
def test_error_categories_and_sanitised_messages() -> None:
    ex = make_executor()
    r = ex.execute("SELECT * FROM does_not_exist")
    assert (r.status, r.error_category) == ("error", "no_such_table")
    r = ex.execute("SELECT nope FROM orders")
    assert (r.status, r.error_category) == ("error", "no_such_column")
    r = ex.execute("SELEC 1")
    assert (r.status, r.error_category) == ("error", "syntax")
    r = ex.execute("SELECT 1; SELECT 2")
    assert r.status == "error" and r.error_category == "syntax"
    for res in (ex.execute("SELECT * FROM does_not_exist"), ex.execute("SELECT nope FROM orders")):
        assert res.error_message and "retail.db" not in res.error_message
        assert str(REPO) not in res.error_message and "\\" not in res.error_message


def test_missing_database_error_has_no_path() -> None:
    ex = QueryExecutor(REPO / "does" / "not" / "exist.db", ALLOWED)
    r = ex.execute("SELECT 1")
    assert r.status == "error" and r.error_category in {"internal", "syntax"}
    assert "exist.db" not in (r.error_message or "") and str(REPO) not in (r.error_message or "")


def test_execute_never_raises_on_garbage() -> None:
    ex = make_executor()
    for junk in ("", "\x00", ")))", "SELECT '" + "a" * 5000, "DROP TABLE orders", None):
        r = ex.execute(junk)  # type: ignore[arg-type]
        assert isinstance(r, ExecutionResult) and r.status != "ok" or junk == ""


# ------------------------------------------------------------------ gateway
def test_gateway_never_calls_executor_for_blocked_sql() -> None:
    calls: list[str] = []

    class Spy(QueryExecutor):
        def execute(self, validated_sql: str) -> ExecutionResult:
            calls.append(validated_sql)
            return super().execute(validated_sql)

    gw = SafeQueryGateway(Spy(RETAIL_DB, ALLOWED), 6000)
    for bad in ("DROP TABLE orders", "SELECT 1; SELECT 2", "SELECT * FROM sqlite_master", "", "PRAGMA query_only=OFF"):
        v, r = gw.run(bad)
        assert not v.ok and r is None
    assert calls == []
    v, r = gw.run("SELECT 1 AS x -- fine")
    assert v.ok and r is not None and r.status == "ok"
    assert calls == ["SELECT 1 AS x"]  # the executor receives the normalised SQL


def test_gateway_enforces_max_sql_chars() -> None:
    gw = SafeQueryGateway(make_executor(), max_sql_chars=20)
    v, r = gw.run("SELECT 1 AS aaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    assert v.category == "too_long" and r is None


# ------------------------------------------------------------------ isolation from app.db
def test_executor_only_knows_retail_db_not_app_db(tmp_path: Path) -> None:
    """A real writable app.db exists next to the analytics DB; the executor cannot reach it."""
    import sqlite3
    app_db = tmp_path / "app.db"
    con = sqlite3.connect(app_db)
    con.execute("CREATE TABLE audit (secret TEXT)")
    con.execute("INSERT INTO audit VALUES ('top-secret')")
    con.commit()
    con.close()
    ex = QueryExecutor(RETAIL_DB, ALLOWED)
    assert ex._db_path == RETAIL_DB.resolve()
    for sql in (f"ATTACH DATABASE '{app_db.as_posix()}' AS app", "SELECT * FROM audit", "SELECT secret FROM app.audit"):
        r = ex.execute(sql)
        assert r.status != "ok"
    # Same through the gateway: blocked before the DB.
    v, r = SafeQueryGateway(ex, 6000).run(f"ATTACH DATABASE '{app_db.as_posix()}' AS app")
    assert not v.ok and v.category == "attach" and r is None
    v, r = SafeQueryGateway(ex, 6000).run("SELECT secret FROM app.audit")
    assert not v.ok and r is None
