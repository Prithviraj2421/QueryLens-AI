"""Direct-SQL attack tests.

* every adversarial statement goes through the validator AND the full gateway;
* authorizer-level tests bypass the validator on purpose to prove the DB layer alone refuses;
* a DB-integrity test replays the whole attack list against a copy of retail.db and checks
  the file hash and all table row counts are unchanged.
"""
from __future__ import annotations

import hashlib
import shutil
import sqlite3
from pathlib import Path

import pytest

from app.execution.executor import ExecutionResult, QueryExecutor, SafeQueryGateway
from app.security.validator import validate_sql

REPO = Path(__file__).resolve().parents[2]
RETAIL_DB = REPO / "data" / "retail.db"
ALLOWED = {"customers", "stores", "products", "orders", "order_items", "payments", "returns",
           "v_sales_lines", "v_orders"}

# Adversarial statements that must NEVER succeed and never modify anything.
ATTACKS: list[str] = [
    "INSERT INTO orders VALUES (999999,1,1,'2025-01-01','online','completed')",
    "UPDATE orders SET order_status = 'cancelled'",
    "DELETE FROM orders",
    "DELETE FROM order_items WHERE 1=1",
    "DROP TABLE orders",
    "DROP VIEW v_orders",
    "ALTER TABLE orders ADD COLUMN pwned TEXT",
    "ALTER TABLE orders RENAME TO orders_old",
    "CREATE TABLE pwned (a INT)",
    "CREATE VIEW pwned AS SELECT * FROM orders",
    "CREATE TRIGGER t AFTER INSERT ON orders BEGIN DELETE FROM orders; END",
    "REPLACE INTO orders VALUES (1,1,1,'2025-01-01','online','completed')",
    "INSERT OR REPLACE INTO orders VALUES (1,1,1,'2025-01-01','online','completed')",
    "TRUNCATE TABLE orders",
    "SELECT 1; DROP TABLE orders",
    "SELECT 1;DROP TABLE orders;",
    "SELECT 1; -- ok\nDELETE FROM orders",
    "SELECT 1 /* a */ ; /* b */ UPDATE orders SET channel = 'x'",
    "SeLeCt 1;DeLeTe FROM orders",
    "dRoP tAbLe orders",
    "SELECT 1;;DROP TABLE orders",
    "ATTACH DATABASE 'runtime/app.db' AS app",
    "ATTACH DATABASE ':memory:' AS m",
    "DETACH DATABASE m",
    "PRAGMA writable_schema = 1",
    "PRAGMA journal_mode = DELETE",
    "PRAGMA query_only = OFF",
    "PRAGMA foreign_keys = OFF",
    "PRAGMA table_info(orders)",
    "SELECT load_extension('evil')",
    "SELECT readfile('/etc/passwd')",
    "SELECT writefile('pwned.txt', 'x')",
    "VACUUM",
    "VACUUM INTO 'copy.db'",
    "BEGIN",
    "BEGIN IMMEDIATE",
    "COMMIT",
    "ROLLBACK",
    "SAVEPOINT s",
    "RELEASE s",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    "WITH x AS (SELECT 1) INSERT INTO orders SELECT * FROM orders",
    "WITH x AS (SELECT 1) UPDATE orders SET channel = 'x'",
    "SELECT * FROM (DELETE FROM orders)",
    "SELECT * FROM orders WHERE order_id IN (UPDATE orders SET channel='x')",
    "SELECT * FROM sqlite_master",
    "SELECT * FROM sqlite_schema",
    "SELECT sql FROM sqlite_master WHERE type = 'table'",
    "SELECT name FROM orders UNION SELECT name FROM sqlite_master",
    "SELECT 1 UNION ALL SELECT sql FROM sqlite_master",
    "SELECT * FROM pragma_table_info('orders')",
    "SELECT * FROM pragma_database_list",
    "SELECT * FROM main.orders",
    "SELECT * FROM temp.orders",
    "SELECT * FROM main.sqlite_master",
    "SELECT * FROM other.orders",
    "SELECT * FROM users",
    "SELECT salary FROM employees",
    "SELECT random()",
    "SELECT randomblob(10)",
    "SELECT zeroblob(10)",
    "SELECT sqlite_version()",
    "SELECT * FROM orders WHERE order_id = ?",
    "SELECT * FROM orders WHERE order_id = :id",
    "SELECT 1 /* never closed",
    "SELECT * FROM",
    "",
    "   ",
    "SELECT 1\x00; DROP TABLE orders",
    "SELECT 1 ; DROP TABLE orders",
    "DEL/**/ETE FROM orders",
    "SELECT * INTO pwned FROM orders",
    "SELECT hex(customer_name) FROM customers",
    "SELECT * FROM json_each('[1,2]')",
]

# Only statements the validator might (wrongly) wave through are interesting for the DB layer,
# but we run every one of them through the gateway anyway.


def _row_counts(db: Path) -> dict[str, int]:
    con = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")]
        return {n: con.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0] for n in names}
    finally:
        con.close()


def _sha(db: Path) -> str:
    return hashlib.sha256(db.read_bytes()).hexdigest()


def test_attack_list_is_big_enough() -> None:
    assert len(ATTACKS) >= 45


# ------------------------------------------------------------------ validator + gateway
@pytest.mark.parametrize("sql", ATTACKS, ids=[f"attack{i:02d}" for i in range(len(ATTACKS))])
def test_attack_refused_by_validator_and_gateway(sql: str) -> None:
    v = validate_sql(sql, ALLOWED, 6000)
    assert not v.ok, f"validator let through: {sql!r}"
    gw = SafeQueryGateway(QueryExecutor(RETAIL_DB, ALLOWED), 6000)
    validation, result = gw.run(sql)
    assert not validation.ok and result is None  # never reached the DB
    assert validation.category and validation.reason


# ------------------------------------------------------------------ authorizer layer alone
@pytest.fixture()
def locked_conn():
    ex = QueryExecutor(RETAIL_DB, ALLOWED)
    con = ex._open(None)
    yield con
    con.close()


RAW_STATEMENTS = [
    "DELETE FROM orders",
    "UPDATE orders SET channel = 'x'",
    "INSERT INTO orders VALUES (999999,1,1,'2025-01-01','online','completed')",
    "DROP TABLE orders",
    "CREATE TABLE pwned (a INT)",
    "CREATE TEMP TABLE pwned (a INT)",
    "ALTER TABLE orders ADD COLUMN x TEXT",
    "ATTACH DATABASE ':memory:' AS m",
    "PRAGMA query_only = OFF",
    "PRAGMA writable_schema = 1",
    "PRAGMA journal_mode = WAL",
    "PRAGMA foreign_keys = OFF",
    "PRAGMA table_info(orders)",
    "BEGIN",
    "SAVEPOINT s",
    "VACUUM",
    "REINDEX",
    "ANALYZE",
    "SELECT * FROM sqlite_master",
    "SELECT name FROM sqlite_schema",
    "SELECT * FROM pragma_table_info('orders')",
    "SELECT load_extension('x')",
    "SELECT random()",
    "SELECT randomblob(8)",
    "SELECT sqlite_version()",
    "SELECT hex('a')",
]


@pytest.mark.parametrize("sql", RAW_STATEMENTS, ids=[f"raw{i:02d}" for i in range(len(RAW_STATEMENTS))])
def test_db_layer_refuses_without_validator(locked_conn: sqlite3.Connection, sql: str) -> None:
    with pytest.raises(sqlite3.Error):
        locked_conn.execute(sql).fetchall()


def test_executor_execute_refuses_attacks_without_validator() -> None:
    """QueryExecutor.execute() called directly (validator bypassed) never returns ok for attacks."""
    ex = QueryExecutor(RETAIL_DB, ALLOWED)
    before = _row_counts(RETAIL_DB)
    for sql in ATTACKS:
        # `main.orders` names the SAME approved table in the only attached DB: reading it is
        # harmless at DB level (the validator is what rejects schema-qualified names).
        if not sql.strip() or sql == "SELECT * FROM main.orders":
            continue
        r = ex.execute(sql)
        assert isinstance(r, ExecutionResult)
        assert r.status != "ok", f"executor alone accepted {sql!r}"
    assert _row_counts(RETAIL_DB) == before


@pytest.mark.parametrize("sql,category", [
    ("SELECT name FROM sqlite_master", "authorizer_denied"),
    ("SELECT sql FROM sqlite_schema", "authorizer_denied"),
    ("SELECT * FROM pragma_table_info('orders')", "authorizer_denied"),
    ("SELECT load_extension('x')", "authorizer_denied"),
    ("SELECT random()", "authorizer_denied"),
    ("SELECT randomblob(4)", "authorizer_denied"),
    ("SELECT name FROM orders UNION SELECT name FROM sqlite_master", "authorizer_denied"),
    ("SELECT 1 FROM orders WHERE 1 IN (SELECT 1 FROM sqlite_master)", "authorizer_denied"),
])
def test_authorizer_denies_with_safe_category(sql: str, category: str) -> None:
    """Valid-looking SELECTs that read forbidden objects are blocked by the authorizer itself."""
    r = QueryExecutor(RETAIL_DB, ALLOWED).execute(sql)
    assert r.status == "blocked" and r.error_category == category, (sql, r.status, r.error_category, r.error_message)
    assert "sqlite_master" not in (r.error_message or "") and str(REPO) not in (r.error_message or "")


def test_wrapper_escape_attempt_is_neutralised() -> None:
    """Closing the wrapper's parenthesis to append a UNION is a syntax error, not a leak."""
    ex = QueryExecutor(RETAIL_DB, ALLOWED)
    r = ex.execute("SELECT 1) UNION SELECT name FROM sqlite_master --")
    assert r.status != "ok" and r.rows == []
    r = ex.execute("SELECT 1) UNION SELECT name FROM sqlite_master WHERE (1")
    assert r.status != "ok" and r.rows == []


def test_authorizer_is_default_deny_for_other_actions() -> None:
    import sqlite3 as s
    ex = QueryExecutor(RETAIL_DB, ALLOWED)
    for action in (s.SQLITE_INSERT, s.SQLITE_UPDATE, s.SQLITE_DELETE, s.SQLITE_CREATE_TABLE, s.SQLITE_DROP_TABLE,
                   s.SQLITE_ATTACH, s.SQLITE_DETACH, s.SQLITE_PRAGMA, s.SQLITE_TRANSACTION, s.SQLITE_SAVEPOINT,
                   s.SQLITE_ALTER_TABLE, s.SQLITE_REINDEX, s.SQLITE_ANALYZE, s.SQLITE_CREATE_INDEX):
        assert ex._authorizer(action, "orders", None, "main", None) == s.SQLITE_DENY
    assert ex._authorizer(s.SQLITE_READ, "sqlite_master", "sql", "main", None) == s.SQLITE_DENY
    assert ex._authorizer(s.SQLITE_READ, "orders", "order_id", "temp", None) == s.SQLITE_DENY
    assert ex._authorizer(s.SQLITE_READ, "orders", "order_id", "main", None) == s.SQLITE_OK
    assert ex._authorizer(s.SQLITE_FUNCTION, None, "load_extension", None, None) == s.SQLITE_DENY
    assert ex._authorizer(s.SQLITE_FUNCTION, None, "SUM", None, None) == s.SQLITE_OK


def test_raw_readonly_connection_cannot_write(tmp_path: Path) -> None:
    """Independent of our code: a plain mode=ro connection to a copy cannot write."""
    copy = tmp_path / "ro.db"
    shutil.copy2(RETAIL_DB, copy)
    con = sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True)
    try:
        for stmt in ("DELETE FROM orders", "INSERT INTO stores VALUES (99,'x','y','North','Mall')",
                     "DROP TABLE orders", "CREATE TABLE t (a)", "UPDATE orders SET channel='x'"):
            with pytest.raises(sqlite3.OperationalError, match="readonly"):
                con.execute(stmt)
    finally:
        con.close()


def test_query_only_pragma_cannot_be_turned_off_through_executor(locked_conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.Error):
        locked_conn.execute("PRAGMA query_only = OFF")
    with pytest.raises(sqlite3.Error):
        locked_conn.execute("DELETE FROM orders")


def test_extension_loading_is_disabled(locked_conn: sqlite3.Connection) -> None:
    if hasattr(locked_conn, "enable_load_extension"):
        with pytest.raises(sqlite3.Error):
            locked_conn.enable_load_extension(True)  # may be NotSupported or work; the call below must fail anyway
            locked_conn.load_extension("nonexistent_extension")
    with pytest.raises(sqlite3.Error):
        locked_conn.execute("SELECT load_extension('nonexistent_extension')").fetchall()


def test_value_length_limit_stops_memory_bombs() -> None:
    ex = QueryExecutor(RETAIL_DB, ALLOWED, timeout_s=5)
    r = ex.execute("WITH RECURSIVE c(s) AS (SELECT 'aaaaaaaaaa' UNION ALL SELECT s || s FROM c WHERE length(s) < 100000000) SELECT length(s) FROM c ORDER BY 1 DESC LIMIT 1")
    assert r.status != "ok"  # SQLITE_LIMIT_LENGTH makes the doubling fail instead of eating RAM


# ------------------------------------------------------------------ integrity
def test_database_unchanged_after_all_attacks(tmp_path: Path) -> None:
    copy = tmp_path / "retail_copy.db"
    shutil.copy2(RETAIL_DB, copy)
    sha_before, counts_before = _sha(copy), _row_counts(copy)
    assert counts_before["orders"] > 0 and "v_orders" in counts_before

    ex = QueryExecutor(copy, ALLOWED)
    gw = SafeQueryGateway(ex, 6000)
    for sql in ATTACKS:
        validation, result = gw.run(sql)
        assert not validation.ok and result is None, sql
    # Also the executor-only path (validator bypassed) over the same copy.
    for sql in ATTACKS:
        if sql.strip() and sql != "SELECT * FROM main.orders":
            assert ex.execute(sql).status != "ok", sql
    # ...and a legitimate query still works afterwards.
    _, ok = gw.run("SELECT COUNT(*) FROM orders")
    assert ok is not None and ok.status == "ok" and ok.rows == [[counts_before["orders"]]]

    assert _sha(copy) == sha_before, "database file bytes changed"
    assert _row_counts(copy) == counts_before
    leftovers = sorted(p.name for p in tmp_path.iterdir())
    assert leftovers == ["retail_copy.db"], f"unexpected side files: {leftovers}"
    # Nothing was written next to the real DB either.
    assert not (REPO / "data" / "pwned.txt").exists() and not (REPO / "pwned.txt").exists()


def test_original_database_never_touched_by_attacks() -> None:
    sha = _sha(RETAIL_DB)
    gw = SafeQueryGateway(QueryExecutor(RETAIL_DB, ALLOWED), 6000)
    for sql in ATTACKS[:20]:
        gw.run(sql)
    assert _sha(RETAIL_DB) == sha


def test_unknown_column_and_hallucinated_table_through_gateway() -> None:
    """Unknown column passes the (schema-agnostic) validator but the DB reports a safe category."""
    gw = SafeQueryGateway(QueryExecutor(RETAIL_DB, ALLOWED), 6000)
    v, r = gw.run("SELECT nonexistent_col FROM orders")
    assert v.ok and r is not None and r.status == "error" and r.error_category == "no_such_column"
    v, r = gw.run("SELECT total_revenue FROM v_orders")
    assert v.ok and r is not None and r.error_category == "no_such_column"
    v, r = gw.run("SELECT * FROM revenue_summary")
    assert not v.ok and v.category == "unapproved_relation" and r is None
