import sqlite3
from pathlib import Path

import pytest

from app.models.schemas import ConversationContext
from app.schema.introspect import SchemaService
from app.semantics.dictionary import BusinessDictionary

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "data" / "retail.db"


@pytest.fixture(scope="module")
def svc() -> SchemaService:
    d = BusinessDictionary.load(ROOT / "data" / "business_dictionary.json")
    return SchemaService(DB, ROOT / "data" / "schema_descriptions.json", d)


def _count(table: str) -> int:
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    try:
        return conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
    finally:
        conn.close()


def test_allowed_relations(svc):
    rel = svc.allowed_relations()
    assert {"customers", "stores", "products", "orders", "order_items", "payments", "returns",
            "v_sales_lines", "v_orders"} <= rel
    assert not any(r.startswith("sqlite_") for r in rel)
    assert all(r == r.lower() for r in rel)


def test_row_counts_match_count_star(svc):
    for t in svc.explorer()["tables"]:
        assert t["row_count"] == _count(t["name"]), t["name"]


def test_explorer_shape_and_kinds(svc):
    ex = svc.explorer()
    kinds = {t["name"]: t["kind"] for t in ex["tables"]}
    assert kinds["v_orders"] == "view" and kinds["orders"] == "table"
    assert ex["dataset_version"] == "retailiq-1.0"
    assert set(ex) >= {"date_range", "relationships", "metrics", "global_rules"}
    assert ex["metrics"] and "revenue_recognised_orders" in ex["global_rules"]
    for t in ex["tables"]:
        assert t["description"] and t["grain"]
        for c in t["columns"]:
            assert set(c) == {"name", "type", "description", "pk", "fk", "sample_values"}
            assert c["type"] and c["description"]


def test_relationships_from_foreign_keys(svc):
    rels = {(r["from_table"], r["from_column"], r["to_table"], r["to_column"]) for r in svc.explorer()["relationships"]}
    assert ("orders", "customer_id", "customers", "customer_id") in rels
    assert ("orders", "store_id", "stores", "store_id") in rels
    assert ("order_items", "order_id", "orders", "order_id") in rels
    assert ("order_items", "product_id", "products", "product_id") in rels
    assert ("payments", "order_id", "orders", "order_id") in rels
    assert ("returns", "order_item_id", "order_items", "order_item_id") in rels
    assert len(rels) == 6


def test_pk_fk_flags(svc):
    cols = {t["name"]: {c["name"]: c for c in t["columns"]} for t in svc.explorer()["tables"]}
    assert cols["orders"]["order_id"]["pk"] is True
    assert cols["orders"]["customer_id"]["fk"] == {"table": "customers", "column": "customer_id"}
    assert cols["v_orders"]["order_id"]["pk"] is False
    assert cols["order_items"]["unit_price_paise"]["description"]


def test_sample_values_only_low_cardinality_text(svc):
    cols = {t["name"]: {c["name"]: c for c in t["columns"]} for t in svc.explorer()["tables"]}
    assert cols["stores"]["region"]["sample_values"] == ["East", "North", "South", "West"]
    assert cols["orders"]["order_status"]["sample_values"] == ["cancelled", "completed", "pending"]
    assert cols["customers"]["customer_name"]["sample_values"] is None
    assert cols["orders"]["order_id"]["sample_values"] is None       # not text
    assert cols["orders"]["order_date"]["sample_values"] is None     # high cardinality


def test_date_range_matches_db(svc):
    conn = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    lo, hi = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM orders").fetchone()
    conn.close()
    assert svc.explorer()["date_range"] == {"min": lo, "max": hi}


def test_preview(svc):
    p = svc.preview("v_sales_lines")
    assert len(p["rows"]) == 10 and "net_revenue_inr" in p["columns"]
    assert len(svc.preview("Orders", limit=3)["rows"]) == 3
    assert len(svc.preview("orders", limit=1000)["rows"]) == 10   # clamped
    for bad in ("sqlite_master", "nope", "orders; DROP TABLE orders", ""):
        with pytest.raises(KeyError):
            svc.preview(bad)


def test_column_names(svc):
    cn = svc.column_names()
    assert "region" in cn["v_sales_lines"] and "collected_inr" in cn["v_orders"]


def test_prompt_context_contents_and_size(svc):
    ctx = svc.prompt_context("revenue by region last year", None)
    assert len(ctx) < 10000                      # ~2500 tokens at 4 chars/token
    for name in svc.allowed_relations():
        assert name in ctx
    assert "sqlite_" not in ctx
    assert "East, North, South, West" in ctx
    assert "Home & Kitchen" in ctx
    assert "paise" in ctx
    assert "NEVER SUM" in ctx and "fan-out" in ctx
    r = svc.explorer()["date_range"]
    assert r["min"] in ctx and r["max"] in ctx
    for c in svc.column_names()["v_sales_lines"]:
        assert c in ctx


def test_prompt_context_relevance_ordering(svc):
    ctx_pay = svc.prompt_context("which payment method has most failed payments", None)
    ctx_ret = svc.prompt_context("which products get returned most", None)
    # views always lead
    assert ctx_pay.index("- v_sales_lines") < ctx_pay.index("- stores")
    assert "- v_orders" in ctx_pay and "- v_sales_lines" in ctx_pay
    base_pay = [ln for ln in ctx_pay.splitlines() if ln.startswith("- ") and "(TABLE" in ln]
    base_ret = [ln for ln in ctx_ret.splitlines() if ln.startswith("- ") and "(TABLE" in ln]
    assert base_pay[0].startswith("- payments")
    assert {l.split(" ")[1] for l in base_ret[:2]} == {"returns", "products"}


def test_prompt_context_uses_conversation_context(svc):
    ctx = ConversationContext(metrics=["average_order_value"], last_question="AOV by channel")
    text = svc.prompt_context("what about premium customers?", ctx)
    first_view = [ln for ln in text.splitlines() if "(VIEW" in ln][0]
    assert first_view.startswith("- v_orders")   # AOV's source view floats to the top


def test_descriptions_fallback(tmp_path, svc):
    # descriptions file knows nothing -> generic fallbacks, still fully functional
    f = tmp_path / "d.json"
    f.write_text('{"tables": {}}', encoding="utf-8")
    d = BusinessDictionary.load(ROOT / "data" / "business_dictionary.json")
    s2 = SchemaService(DB, f, d)
    ex = {t["name"]: t for t in s2.explorer()["tables"]}
    assert ex["orders"]["description"] and ex["orders"]["grain"]
    c = {c["name"]: c for c in ex["order_items"]["columns"]}
    assert c["order_id"]["description"].startswith("Foreign key")
    assert "paise" in c["unit_price_paise"]["description"]
    assert s2.allowed_relations() == svc.allowed_relations()


def test_db_opened_read_only(svc):
    # the service must be able to read but its connection must refuse writes
    conn = svc._connect()
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE x(a)")
    finally:
        conn.close()
