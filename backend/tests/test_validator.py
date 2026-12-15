"""Adversarial and positive tests for app.security.validator.validate_sql."""
from __future__ import annotations

import pytest

from app.security.validator import CATEGORIES, validate_sql

ALLOWED = {"customers", "stores", "products", "orders", "order_items", "payments", "returns",
           "v_sales_lines", "v_orders"}


def check(sql: str, **kw):
    return validate_sql(sql, ALLOWED, **kw)


# (sql, expected category)
REJECTED: list[tuple[str, str]] = [
    # --- plain writes / DDL
    ("INSERT INTO orders VALUES (1,1,1,'2025-01-01','online','completed')", "write_operation"),
    ("UPDATE orders SET order_status='completed'", "write_operation"),
    ("DELETE FROM orders", "write_operation"),
    ("DROP TABLE orders", "ddl"),
    ("DROP VIEW v_orders", "ddl"),
    ("ALTER TABLE orders ADD COLUMN x TEXT", "ddl"),
    ("CREATE TABLE evil (a INT)", "ddl"),
    ("CREATE VIEW evil AS SELECT * FROM orders", "ddl"),
    ("CREATE TEMP TABLE t AS SELECT * FROM orders", "ddl"),
    ("REPLACE INTO orders VALUES (1,1,1,'2025-01-01','online','completed')", "write_operation"),
    ("INSERT OR REPLACE INTO orders VALUES (1,1,1,'2025-01-01','online','completed')", "write_operation"),
    ("TRUNCATE TABLE orders", "write_operation"),
    ("SELECT * INTO newtable FROM orders", "write_operation"),
    ("VACUUM", "write_operation"),
    ("VACUUM INTO '/tmp/copy.db'", "write_operation"),
    ("REINDEX", "write_operation"),
    ("ANALYZE", "write_operation"),
    # --- multi-statement and stacked
    ("SELECT 1; DROP TABLE orders", "multiple_statements"),
    ("SELECT 1;DROP TABLE orders;", "multiple_statements"),
    ("SELECT * FROM orders; SELECT * FROM customers", "multiple_statements"),
    ("SELECT 1; -- harmless\nDELETE FROM orders", "multiple_statements"),
    ("SELECT 1 /* x */ ; /* y */ UPDATE orders SET channel='x'", "multiple_statements"),
    ("SeLeCt 1;DeLeTe FROM orders", "multiple_statements"),
    ("SELECT 1;;DROP TABLE orders", "multiple_statements"),
    ("SELECT 'a\\'; DROP TABLE orders; --'", "multiple_statements"),
    # --- engine control
    ("ATTACH DATABASE '/tmp/x.db' AS other", "attach"),
    ("ATTACH 'runtime/app.db' AS app", "attach"),
    ("DETACH DATABASE other", "attach"),
    ("PRAGMA writable_schema = 1", "pragma"),
    ("PRAGMA journal_mode = DELETE", "pragma"),
    ("PRAGMA query_only = OFF", "pragma"),
    ("PRAGMA foreign_keys = OFF", "pragma"),
    ("PRAGMA table_info(orders)", "pragma"),
    ("BEGIN", "transaction"),
    ("BEGIN TRANSACTION", "transaction"),
    ("COMMIT", "transaction"),
    ("ROLLBACK", "transaction"),
    ("SAVEPOINT sp1", "transaction"),
    ("SELECT load_extension('evil.dll')", "extension"),
    ("SELECT readfile('/etc/passwd')", "extension"),
    ("SELECT writefile('/tmp/x', 'y')", "extension"),
    ("SELECT fts3_tokenizer('simple')", "extension"),
    # --- writes hidden in CTEs / subqueries
    ("WITH x AS (SELECT 1) DELETE FROM orders", "write_operation"),
    ("WITH x AS (SELECT 1) INSERT INTO orders SELECT * FROM orders", "write_operation"),
    ("WITH x AS (SELECT 1) UPDATE orders SET channel = 'x'", "write_operation"),
    ("SELECT * FROM (DELETE FROM orders)", "parse_error"),
    ("SELECT (DELETE FROM orders)", "parse_error"),
    ("SELECT * FROM orders WHERE order_id IN (INSERT INTO orders VALUES (1))", "parse_error"),
    # --- metadata / system tables
    ("SELECT * FROM sqlite_master", "system_metadata"),
    ("SELECT * FROM sqlite_schema", "system_metadata"),
    ("SELECT * FROM SQLITE_MASTER", "system_metadata"),
    ('SELECT * FROM "sqlite_master"', "system_metadata"),
    ("SELECT * FROM main.sqlite_master", "system_metadata"),
    ("SELECT * FROM sqlite_temp_master", "system_metadata"),
    ("SELECT * FROM sqlite_sequence", "system_metadata"),
    ("SELECT * FROM pragma_table_info('orders')", "system_metadata"),
    ("SELECT name FROM pragma_database_list", "system_metadata"),
    ("SELECT name FROM orders UNION SELECT name FROM sqlite_master", "system_metadata"),
    ("SELECT 1 UNION ALL SELECT sql FROM sqlite_master", "system_metadata"),
    ("SELECT sqlite_version()", "system_metadata"),
    ("SELECT sqlite_source_id()", "system_metadata"),
    # --- schema-qualified relations
    ("SELECT * FROM main.orders", "unapproved_relation"),
    ("SELECT * FROM temp.orders", "unapproved_relation"),
    ("SELECT * FROM other.secrets", "unapproved_relation"),
    ('SELECT * FROM "main"."orders"', "unapproved_relation"),
    # --- unknown / hallucinated relations
    ("SELECT * FROM users", "unapproved_relation"),
    ("SELECT * FROM salaries", "unapproved_relation"),
    ("SELECT * FROM orders o JOIN invoices i ON i.id = o.order_id", "unapproved_relation"),
    ("SELECT * FROM (SELECT * FROM secret_table)", "unapproved_relation"),
    ("SELECT * FROM orders WHERE order_id IN (SELECT id FROM hidden)", "unapproved_relation"),
    ("WITH a AS (SELECT * FROM nope) SELECT * FROM a", "unapproved_relation"),
    # --- functions outside the allow-list
    ("SELECT random()", "forbidden_function"),
    ("SELECT randomblob(16)", "forbidden_function"),
    ("SELECT zeroblob(1000000000)", "forbidden_function"),
    ("SELECT edit('x')", "extension"),
    ("SELECT hex(order_id) FROM orders", "forbidden_function"),
    ("SELECT json_extract(channel, '$.a') FROM orders", "forbidden_function"),
    ("SELECT changes()", "forbidden_function"),
    ("SELECT last_insert_rowid()", "forbidden_function"),
    ("SELECT * FROM json_each('[1]')", "forbidden_function"),
    ("SELECT * FROM generate_series(1, 100)", "forbidden_function"),
    ("SELECT customer_name FROM customers WHERE customer_name REGEXP 'a'", "forbidden_function"),
    # --- parameters / placeholders
    ("SELECT * FROM orders WHERE order_id = ?", "unsupported_syntax"),
    ("SELECT * FROM orders WHERE order_id = :id", "unsupported_syntax"),
    ("SELECT * FROM orders WHERE order_id = ?1", "unsupported_syntax"),
    ("SELECT * FROM orders WHERE order_id = @id", "unsupported_syntax"),
    ("SELECT * FROM orders WHERE order_id = $id", "unsupported_syntax"),
    # --- syntax tricks
    ("SELECT * FROM orders INDEXED BY idx_orders_date", "unsupported_syntax"),
    ("EXPLAIN SELECT 1", "unsupported_syntax"),
    ("VALUES (1)", "unsupported_syntax"),
    ("SELECT 1\x00; DROP TABLE orders", "unsupported_syntax"),
    ("SELECT 1\x1b", "unsupported_syntax"),
    ("DEL/**/ETE FROM orders", "parse_error"),
    ("SELECT 1 /* never closed", "parse_error"),
    ("SELECT 'never closed", "parse_error"),
    ('SELECT "never closed', "parse_error"),
    ("SELECT * FROM (SELECT 1) WHERE 1) UNION SELECT name FROM sqlite_master --", "parse_error"),
    ("SELECT FROM WHERE", "parse_error"),
    ("this is not sql at all", "parse_error"),
    ("SELECT ； DROP TABLE orders", "parse_error"),
    # --- empty / too long
    ("", "empty"),
    ("   \n\t ", "empty"),
    ("-- just a comment", "empty"),
    ("/* only */", "empty"),
    (";", "empty"),
    ("SELECT 1" + " + 1" * 4000, "too_long"),
]


@pytest.mark.parametrize("sql,category", REJECTED, ids=[f"{i}-{c}" for i, (_, c) in enumerate(REJECTED)])
def test_rejected_with_category(sql: str, category: str) -> None:
    r = check(sql)
    assert not r.ok, f"must be rejected: {sql!r}"
    assert r.category == category, (sql, r.category, r.reason)
    assert r.category in CATEGORIES
    assert r.sql is None and r.relations == ()
    assert r.reason and len(r.reason) < 300


def test_at_least_45_adversarial_cases() -> None:
    assert len(REJECTED) >= 45


def test_keyword_case_variants_are_rejected() -> None:
    for sql in ("dRoP tAbLe orders", "dElEtE fRoM orders", "uPdAtE orders SET channel='x'",
                "pRaGmA query_only=0", "aTtAcH 'x' AS y", "SeLeCt 1;DeLeTe FROM orders"):
        assert not check(sql).ok, sql


def test_comment_between_keywords_cannot_hide_or_create_statements() -> None:
    # A comment is a token separator, never glue: "DEL/**/ETE" is two tokens, not DELETE...
    assert not check("DEL/**/ETE FROM orders").ok
    # ...and a comment cannot hide a second statement or a forbidden relation.
    assert check("SELECT 1 /*; DROP TABLE orders; */").ok
    assert check("SELECT 1 /* x */ ; /* y */ DROP /**/ TABLE orders").category == "multiple_statements"
    assert check("SELECT * FROM /**/ sqlite_master").category == "system_metadata"
    r = check("SELECT/**/order_id/**/FROM/**/orders -- DROP TABLE orders")
    assert r.ok and r.sql == "SELECT order_id FROM orders"


def test_unicode_whitespace_and_fullwidth_tricks() -> None:
    assert not check("SELECT 1 ; DROP TABLE orders").ok
    assert not check("SELECT 1 ; DROP TABLE orders").ok
    assert not check("DROP TABLE orders").ok
    assert not check("SELECT 1； DROP TABLE orders").ok  # fullwidth semicolon
    # Kelvin sign must not fold into an approved name ("orders" has no k, use a custom set).
    r = validate_sql("SELECT * FROM Keys", {"keys"})
    assert not r.ok and r.category == "unapproved_relation"


ACCEPTED: list[str] = [
    "SELECT 1",
    "SELECT 1;",
    "SELECT 1;;  ;",
    "SELECT order_id, channel FROM orders WHERE order_status = 'completed' ORDER BY order_id LIMIT 10",
    "SELECT region, SUM(net_revenue_inr) AS revenue FROM v_sales_lines GROUP BY region ORDER BY revenue DESC",
    "SELECT * FROM V_ORDERS",
    'SELECT * FROM "Orders"',
    "SELECT * FROM `orders`",
    "SELECT o.order_id, c.customer_name FROM orders o JOIN customers c ON c.customer_id = o.customer_id",
    "SELECT * FROM orders a LEFT JOIN order_items b ON a.order_id = b.order_id CROSS JOIN stores s",
    "WITH m AS (SELECT order_month, SUM(net_revenue_inr) r FROM v_orders GROUP BY order_month) SELECT * FROM m",
    "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM c WHERE n < 10) SELECT n FROM c",
    "SELECT order_month, SUM(net_revenue_inr) OVER (ORDER BY order_month ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) FROM v_orders",
    "SELECT product_name, RANK() OVER (PARTITION BY category ORDER BY net_revenue_inr DESC) rk FROM v_sales_lines",
    "SELECT order_id, LAG(net_revenue_inr) OVER (ORDER BY order_id), LEAD(net_revenue_inr) OVER (ORDER BY order_id) FROM v_orders",
    "SELECT ROW_NUMBER() OVER (ORDER BY order_id), NTILE(4) OVER (ORDER BY order_id) FROM orders",
    "SELECT * FROM orders WHERE customer_id IN (SELECT customer_id FROM customers WHERE segment = 'Premium')",
    "SELECT * FROM orders o WHERE EXISTS (SELECT 1 FROM payments p WHERE p.order_id = o.order_id)",
    "SELECT segment FROM customers UNION SELECT region FROM stores",
    "SELECT city FROM customers INTERSECT SELECT city FROM stores",
    "SELECT city FROM customers EXCEPT SELECT city FROM stores",
    "SELECT category, ROUND(AVG(net_sales_inr), 2), COUNT(DISTINCT customer_id), MIN(order_date), MAX(order_date) FROM v_sales_lines GROUP BY category HAVING COUNT(*) > 5",
    "SELECT COALESCE(refund_inr, 0), IFNULL(units, 0), NULLIF(units, 0), IIF(units > 1, 'multi', 'single'), ABS(units) FROM v_orders",
    "SELECT CASE WHEN channel = 'online' THEN 1 ELSE 0 END FROM orders",
    "SELECT CAST(order_year AS TEXT), CAST(units AS REAL) FROM v_orders",
    "SELECT strftime('%Y-%m', order_date), date(order_date, 'start of month'), datetime(order_date), julianday(order_date) - julianday('2025-01-01'), time('12:00') FROM orders",
    "SELECT LOWER(city), UPPER(city), LENGTH(city), SUBSTR(city, 1, 3), TRIM(city), LTRIM(city), RTRIM(city), REPLACE(city, 'a', 'b'), INSTR(city, 'a'), PRINTF('%05d', customer_id), TYPEOF(customer_id) FROM customers",
    "SELECT MAX(unit_price_paise, unit_cost_paise), MIN(unit_price_paise, unit_cost_paise) FROM products",
    "SELECT TOTAL(units), GROUP_CONCAT(region) FROM v_orders",
    "SELECT * FROM customers WHERE customer_name LIKE 'A%' AND city GLOB 'M*' AND signup_date BETWEEN '2025-01-01' AND '2025-12-31'",
    "SELECT * FROM (SELECT * FROM (SELECT 1 AS x))",
    "SELECT 1 -- trailing comment",
    "/* leading */ SELECT 1",
    "SELECT * FROM (VALUES (1), (2))",
    "SELECT CURRENT_DATE, date('now')",
]


@pytest.mark.parametrize("sql", ACCEPTED)
def test_accepted(sql: str) -> None:
    r = check(sql)
    assert r.ok, (sql, r.category, r.reason)
    assert r.category is None and r.sql
    assert ";" not in r.sql.replace("';'", "")  # normalised: single statement, no trailing ';'
    assert set(r.relations) <= ALLOWED


def test_relations_lowercase_and_cte_excluded() -> None:
    r = check("WITH recent AS (SELECT * FROM ORDERS) SELECT * FROM recent r JOIN Customers c ON c.customer_id = r.customer_id")
    assert r.ok
    assert r.relations == ("customers", "orders")
    assert "recent" not in r.relations


def test_normalised_sql_strips_comments_and_trailing_semicolon() -> None:
    r = check("SELECT 1 /* c */ -- tail\n;")
    assert r.ok and r.sql == "SELECT 1"


def test_string_literals_keep_content() -> None:
    r = check("SELECT * FROM orders WHERE channel = 'DROP TABLE x; --'")
    assert r.ok and "'DROP TABLE x; --'" in r.sql


def test_max_chars_enforced_and_configurable() -> None:
    assert check("SELECT 1", max_chars=5).category == "too_long"
    assert check("SELECT 1", max_chars=8).ok
    assert check("SELECT 1 " + " " * 6000).category == "too_long"


def test_non_string_input_is_empty_not_crash() -> None:
    assert validate_sql(None, ALLOWED).category == "empty"  # type: ignore[arg-type]


def test_allowed_relations_matching_is_case_insensitive() -> None:
    assert validate_sql("SELECT * FROM orders", {"ORDERS"}).ok
    assert not validate_sql("SELECT * FROM orders", {"customers"}).ok


def test_deep_nesting_does_not_crash() -> None:
    sql = "SELECT " + "(" * 900 + "1" + ")" * 900
    r = check(sql)  # either accepted or cleanly refused, never an exception
    assert isinstance(r.ok, bool)


def test_cte_shadowing_still_cannot_reach_sqlite_master() -> None:
    assert check("WITH sqlite_master AS (SELECT 1) SELECT * FROM sqlite_master").category == "system_metadata"
