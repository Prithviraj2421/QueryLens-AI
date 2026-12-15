from app.visualization.charts import build_chart, infer_columns


def chart(cols, rows, **kw):
    return build_chart(infer_columns(cols, rows), rows, **kw)


# ------------------------------------------------------------------ infer_columns
def test_infer_types():
    cols = ["order_month", "region", "net_revenue_inr", "return_rate", "units", "order_count", "order_id", "quantity"]
    rows = [["2026-01", "North", 1000.5, 4.2, 10, 3, 1, 7]]
    m = {c.name: c for c in infer_columns(cols, rows)}
    assert m["order_month"].type == "date"
    assert m["region"].type == "text"
    assert (m["net_revenue_inr"].type, m["net_revenue_inr"].unit) == ("currency", "INR")
    assert (m["return_rate"].type, m["return_rate"].unit) == ("percent", "%")
    assert (m["units"].type, m["units"].unit) == ("number", "units")
    assert (m["order_count"].type, m["order_count"].unit) == ("number", "count")
    assert m["order_id"].type == "text"            # identifiers are labels
    assert m["quantity"].unit == "units"
    assert m["net_revenue_inr"].label == "Net Revenue"
    assert m["order_month"].label == "Month"


def test_infer_year_quarter_and_metric_units_override():
    cols = ["order_year", "order_quarter", "mystery", "avg_order_value"]
    rows = [[2025, "2025-Q1", 5, 10.0], [2026, "2025-Q2", 6, 12.0]]
    m = {c.name: c for c in infer_columns(cols, rows, {"mystery": "INR"})}
    assert m["order_year"].type == "date" and m["order_quarter"].type == "date"
    assert (m["mystery"].type, m["mystery"].unit) == ("currency", "INR")
    assert m["avg_order_value"].type == "currency"
    plain = infer_columns(["foo"], [[1], [2]])[0]
    assert plain.type == "number" and plain.unit is None


def test_infer_text_when_name_date_but_values_not():
    m = infer_columns(["month_name", "sales_date"], [["January", "2026-01-05"]])
    assert m[0].type == "text" and m[1].type == "date"


# ------------------------------------------------------------------ chart selection
def test_empty():
    c = chart(["region", "net_revenue_inr"], [])
    assert c.type == "empty" and c.data == [] and "no rows" in c.reason


def test_kpi():
    c = chart(["net_revenue_inr"], [[123456.78]], title="Total revenue")
    assert c.type == "kpi" and c.y == ["net_revenue_inr"] and c.y_format == "currency"
    assert c.data == [{"net_revenue_inr": 123456.78}] and c.title == "Total revenue"


def test_line_sorted_chronologically():
    rows = [["2026-03", 30.0], ["2026-01", 10.0], ["2026-02", 20.0]]
    c = chart(["order_month", "net_revenue_inr"], rows)
    assert c.type == "line" and c.x == "order_month"
    assert [d["order_month"] for d in c.data] == ["2026-01", "2026-02", "2026-03"]
    assert [d["net_revenue_inr"] for d in c.data] == [10.0, 20.0, 30.0]
    assert "sorted chronologically" in c.reason
    assert c.title == "Net Revenue by Month"


def test_quarter_and_year_sorting():
    c = chart(["order_quarter", "units"], [["2026-Q1", 5], ["2025-Q4", 4], ["2025-Q2", 3]])
    assert [d["order_quarter"] for d in c.data] == ["2025-Q2", "2025-Q4", "2026-Q1"]
    c2 = chart(["order_year", "orders_count"], [[2026, 5], [2025, 4]])
    assert c2.type == "line" and [d["order_year"] for d in c2.data] == [2025, 2026]
    assert c2.y_format == "integer"


def test_multi_line_same_unit_wide():
    rows = [["2025-01", 100.0, 40.0], ["2025-02", 110.0, 45.0]]
    c = chart(["order_month", "net_revenue_inr", "gross_profit_inr"], rows)
    assert c.type == "multi_line" and c.y == ["net_revenue_inr", "gross_profit_inr"] and c.series is None


def test_multi_line_series_column_long_format():
    rows = [["2025-02", "North", 5.0], ["2025-01", "North", 4.0], ["2025-01", "South", 3.0], ["2025-02", "South", 2.0]]
    c = chart(["order_month", "region", "net_revenue_inr"], rows)
    assert c.type == "multi_line" and c.series == "region" and c.y == ["net_revenue_inr"]
    assert len(c.data) == 4 and c.data[0]["order_month"] == "2025-01"


def test_mixed_units_over_time_is_table():
    c = chart(["order_month", "net_revenue_inr", "return_rate"], [["2025-01", 1.0, 2.0], ["2025-02", 2.0, 3.0]])
    assert c.type == "table" and "different units" in c.reason


def test_bar_few_short_categories():
    c = chart(["region", "net_revenue_inr"], [["North", 4.0], ["South", 3.0], ["East", 2.0], ["West", 1.0]])
    assert c.type == "bar" and c.x == "region" and c.y_format == "currency"
    assert c.y_label == "Net Revenue (INR)"


def test_hbar_many_categories_and_long_labels():
    rows = [[f"Category {i}", float(i)] for i in range(8)]
    assert chart(["category", "net_revenue_inr"], rows).type == "hbar"
    rows2 = [["A very long product name indeed", 1.0], ["Another really long product name", 2.0]]
    assert chart(["product_name", "net_revenue_inr"], rows2).type == "hbar"


def test_donut_only_with_share_intent():
    rows = [["online", 60.0], ["offline", 40.0]]
    assert chart(["channel", "net_revenue_inr"], rows).type == "bar"
    d = chart(["channel", "net_revenue_inr"], rows, intent="distribution")
    assert d.type == "donut" and d.y == ["net_revenue_inr"]
    assert chart(["channel", "net_revenue_inr"], rows, chart_hint="donut").type == "donut"


def test_donut_rejected_for_negative_many_rate_and_nulls():
    neg = chart(["channel", "net_revenue_inr"], [["a", 5.0], ["b", -1.0]], intent="share")
    assert neg.type == "bar" and "negative" in neg.reason
    many = chart(["category", "units"], [[f"c{i}", i] for i in range(8)], intent="distribution")
    assert many.type == "hbar" and "categories" in many.reason
    rate = chart(["category", "return_rate"], [["a", 5.0], ["b", 6.0]], intent="distribution")
    assert rate.type == "bar" and "not additive" in rate.reason
    avg = chart(["category", "avg_order_value"], [["a", 5.0], ["b", 6.0]], chart_hint="donut")
    assert avg.type == "bar"
    nulls = chart(["channel", "net_revenue_inr"], [["a", 5.0], ["b", None]], intent="share")
    assert nulls.type == "bar" and "missing" in nulls.reason


def test_grouped_bar_multiple_metrics():
    rows = [["North", 10.0, 4.0], ["South", 8.0, 3.0]]
    c = chart(["region", "net_revenue_inr", "gross_profit_inr"], rows)
    assert c.type == "bar" and c.y == ["net_revenue_inr", "gross_profit_inr"]


def test_grouped_bar_mixed_units_is_table():
    c = chart(["region", "net_revenue_inr", "return_rate"], [["North", 10.0, 4.0], ["South", 8.0, 3.0]])
    assert c.type == "table"


def test_scatter_two_numeric_and_hint():
    c = chart(["units", "net_revenue_inr"], [[1, 10.0], [2, 25.0], [3, 28.0]])
    assert c.type == "scatter" and c.x == "units" and c.y == ["net_revenue_inr"]
    h = chart(["product_name", "units", "net_revenue_inr"], [["A", 1, 10.0], ["B", 2, 25.0]], chart_hint="scatter")
    assert h.type == "scatter" and h.x == "units"
    assert {"product_name", "units", "net_revenue_inr"} >= set(h.data[0]) >= {"units", "net_revenue_inr"}


def test_table_for_wide_and_detail():
    cols = ["order_id", "customer_name", "store_name", "region", "net_revenue_inr"]
    rows = [[1, "A", "S1", "North", 10.0], [2, "B", "S2", "South", 20.0]]
    c = chart(cols, rows)
    assert c.type == "table" and len(c.data[0]) == 5
    assert chart(["region", "net_revenue_inr"], [["N", 1.0], ["S", 2.0]], chart_hint="table").type == "table"
    assert chart(["region", "category", "net_revenue_inr"], [["N", "A", 1.0], ["S", "B", 2.0]]).type == "table"


def test_nulls_kept_with_warning():
    c = chart(["order_month", "net_revenue_inr"], [["2025-01", 1.0], ["2025-02", None], ["2025-03", 3.0]])
    assert c.type == "line"
    assert c.data[1]["net_revenue_inr"] is None
    assert any("null" in w for w in c.warnings)


def test_truncated_and_many_points_warnings():
    rows = [[f"2025-01-{(i % 28) + 1:02d}", float(i)] for i in range(300)]
    # distinct dates are not needed for the point-count check
    cols = infer_columns(["order_date", "net_revenue_inr"], rows)
    c = build_chart(cols, rows, truncated=True)
    assert len(c.data) == 300                                    # nothing dropped
    assert "Result truncated to 300 rows" in c.warnings
    assert any("300 points" in w for w in c.warnings)


def test_data_is_verbatim_from_rows():
    rows = [["North", 12.345], ["South", 6.7]]
    c = chart(["region", "net_revenue_inr"], rows)
    assert c.data == [{"region": "North", "net_revenue_inr": 12.345}, {"region": "South", "net_revenue_inr": 6.7}]


def test_too_many_categories_table():
    rows = [[f"p{i}", float(i)] for i in range(40)]
    c = chart(["product_name", "net_revenue_inr"], rows)
    assert c.type == "table" and len(c.data) == 40


def test_bad_row_width_raises():
    import pytest
    with pytest.raises(ValueError):
        build_chart(infer_columns(["a", "b"], []), [[1]])
