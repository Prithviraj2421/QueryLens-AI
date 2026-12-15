from pathlib import Path

import pytest

from app.semantics.dictionary import BusinessDictionary, DictionaryError

DICT_PATH = Path(__file__).resolve().parents[2] / "data" / "business_dictionary.json"


@pytest.fixture(scope="module")
def d() -> BusinessDictionary:
    return BusinessDictionary.load(DICT_PATH)


def test_load_basic(d):
    assert d.version and d.dataset_version
    ids = [m["id"] for m in d.metrics()]
    assert "net_revenue" in ids and len(ids) == len(set(ids))
    assert d.get("net_revenue")["source"] == "v_sales_lines"
    assert d.get("nope") is None


@pytest.mark.parametrize("text,expected_first", [
    ("What was revenue last year?", "net_revenue"),
    ("show me AOV by region", "average_order_value"),
    ("average order value per channel", "average_order_value"),
    ("What is the Return Rate by category", "return_rate"),
    ("total profit", "gross_profit"),
    ("gross revenue by month", "gross_sales"),
])
def test_match_expected(d, text, expected_first):
    assert d.match_metrics(text)[0] == expected_first


def test_return_rate_beats_returns(d):
    # "return rate" must not additionally trigger returned_units through the shorter "returns"/"return"
    assert d.match_metrics("return rate by region") == ["return_rate"]


def test_gross_revenue_beats_revenue(d):
    assert d.match_metrics("gross revenue") == ["gross_sales"]


def test_word_boundaries(d):
    assert d.match_metrics("the sales of aovx") == ["net_sales"]  # 'aovx' is not AOV
    assert d.match_metrics("nothing relevant here") == []


def test_multiple_metrics(d):
    got = d.match_metrics("revenue and number of orders")
    assert set(got) == {"net_revenue", "completed_orders"}


def test_refs(d):
    refs = d.refs(["net_revenue", "unknown", "return_rate"])
    assert [r.id for r in refs] == ["net_revenue", "return_rate"]
    assert refs[0].unit == "INR" and refs[0].definition


def test_prompt_block_all_and_selected(d):
    full = d.prompt_block()
    assert "completed_orders" in full and "SUM(net_revenue_inr)" in full and "QUERY PATTERNS" in full
    assert "revenue_recognised_orders" in full and "v_orders" in full
    sel = d.prompt_block(["return_rate"])
    assert "return_rate" in sel and "SUM(net_revenue_inr)" not in sel
    assert "join fan-out" in sel          # query patterns always present
    assert len(sel) < len(full)


def test_raw_is_json_content(d):
    assert d.raw()["currency"] == "INR"


def test_validation_rejects_bad_dictionary():
    with pytest.raises(DictionaryError):
        BusinessDictionary({"version": "1"})
    base = {"version": "1", "dataset_version": "x", "global_rules": {}, "grains": {}, "query_patterns": [],
            "metrics": [{"id": "a", "name": "A", "unit": "INR", "definition": "d", "sql": "s"}]}
    with pytest.raises(DictionaryError):
        BusinessDictionary(base)  # missing 'source'
