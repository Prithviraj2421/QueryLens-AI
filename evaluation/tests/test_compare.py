"""Unit tests for evaluation/compare.py (run with the backend venv python)."""
from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT))  # makes the `evaluation` package importable

from evaluation.compare import compare_results, compare_results_detailed, values_equal  # noqa: E402

TOL = {"abs": 0.01, "rel": 0.0}


def table(cols, rows, ordered=False, **kw):
    return {"type": "table", "columns": cols, "rows": rows, "ordered": ordered, "tolerance": TOL, **kw}


def scalar(col, value, **kw):
    return {"type": "scalar", "columns": [col], "rows": [[value]], "ordered": False, "tolerance": TOL, **kw}


def test_scalar_exact_integer():
    assert compare_results(scalar("n", 500), ["n"], [[500]])[0]


def test_scalar_float_within_abs_tolerance():
    assert compare_results(scalar("v", 100.0), ["v"], [[100.004]])[0]


def test_scalar_outside_tolerance_fails_with_message():
    ok, msg = compare_results(scalar("v", 100.0), ["v"], [[100.5]])
    assert not ok and "expected 100.0" in msg and "100.5" in msg


def test_relative_tolerance():
    exp = scalar("v", 1_000_000.0, tolerance={"abs": 0.0, "rel": 1e-4})
    assert compare_results(exp, ["v"], [[1_000_050.0]])[0]
    assert not compare_results(exp, ["v"], [[1_000_500.0]])[0]


def test_scalar_column_name_differs_falls_back_to_position():
    ok, msg = compare_results(scalar("registered_customers", 500), ["total"], [[500]])
    assert ok and "position" in msg


def test_scalar_multiple_rows_fails():
    assert not compare_results(scalar("n", 1), ["n"], [[1], [1]])[0]


def test_column_match_is_case_insensitive_and_reordered():
    exp = table(["Region", "Revenue"], [["North", 10.0]])
    assert compare_results(exp, ["revenue", "REGION"], [[10.0, "north"]])[0]


def test_extra_actual_columns_allowed_when_expected_present():
    exp = table(["region", "revenue"], [["North", 10.0], ["South", 5.0]])
    assert compare_results(exp, ["region", "orders", "revenue"], [["North", 3, 10.0], ["South", 2, 5.0]])[0]


def test_wrong_column_count_without_name_match_is_wrong_columns():
    exp = table(["a", "b"], [[1, 2]])
    ok, msg, kind = compare_results_detailed(exp, ["x", "y", "z"], [[1, 2, 3]])
    assert not ok and kind == "wrong_columns"


def test_unordered_rows_any_order():
    exp = table(["k", "v"], [["a", 1], ["b", 2], ["c", 3]])
    assert compare_results(exp, ["k", "v"], [["c", 3], ["a", 1], ["b", 2]])[0]


def test_ordered_rows_order_matters():
    exp = table(["k", "v"], [["a", 2], ["b", 1]], ordered=True)
    ok, msg = compare_results(exp, ["k", "v"], [["b", 1], ["a", 2]])
    assert not ok and "row 1 differs" in msg


def test_row_count_mismatch_message():
    exp = table(["k"], [["a"], ["b"]])
    ok, msg = compare_results(exp, ["k"], [["a"]])
    assert not ok and "expected 2, got 1" in msg and "missing" in msg


def test_none_only_equals_none():
    assert values_equal(None, None, TOL)
    assert not values_equal(None, 0, TOL)
    assert not values_equal(0, None, TOL)
    assert not values_equal("", None, TOL)
    assert compare_results(table(["v"], [[None]]), ["v"], [[None]])[0]
    assert not compare_results(table(["v"], [[None]]), ["v"], [[0]])[0]


def test_bool_is_not_treated_as_arbitrary_number_mismatch():
    # True normalises to 1 so a 0/1 flag compares numerically, but True != 2
    assert values_equal(1, True, TOL)
    assert not values_equal(2, True, TOL)


def test_date_normalisation():
    assert values_equal("2026-03-01", dt.date(2026, 3, 1), TOL)
    assert values_equal("2026-03-01", "2026-03-01 00:00:00", TOL)
    assert values_equal("2026-03-01", dt.datetime(2026, 3, 1), TOL)
    assert not values_equal("2026-03-01", "2026-03-02", TOL)


def test_string_normalisation_whitespace_and_case():
    assert values_equal("Home  & Kitchen", " home & kitchen ", TOL)


def test_numeric_string_compares_numerically():
    assert values_equal(1234.5, "1,234.50", TOL)
    assert values_equal("12", 12, TOL)
    assert not values_equal(12, "13", TOL)


def test_prefix_ok_allows_extra_ranked_rows():
    exp = table(["region", "rev"], [["West", 9.0]], ordered=True, prefix_ok=True)
    assert compare_results(exp, ["region", "rev"], [["West", 9.0], ["East", 8.0]])[0]
    ok, _ = compare_results(exp, ["region", "rev"], [["East", 8.0], ["West", 9.0]])
    assert not ok


def test_keyed_diff_message():
    exp = table(["region", "rev"], [["North", 10.0], ["South", 5.0]], key_columns=["region"])
    ok, msg = compare_results(exp, ["region", "rev"], [["North", 10.0], ["South", 6.0]])
    assert not ok and "South" in msg and "expected" in msg


def test_non_table_expected_is_not_comparable():
    ok, msg = compare_results({"type": "clarification"}, ["a"], [[1]])
    assert not ok and "not a result table" in msg


def test_duplicate_rows_are_matched_one_to_one():
    exp = table(["k"], [["a"], ["a"], ["b"]])
    assert not compare_results(exp, ["k"], [["a"], ["b"], ["b"]])[0]
    assert compare_results(exp, ["k"], [["b"], ["a"], ["a"]])[0]


# ----------------------------------------------------------------------------- value-based column alias fallback
def q25_expected(**kw):
    return table(["product_name", "revenue_decline_inr"], [["Alpha", 300.0], ["Beta", 200.0], ["Gamma", 100.0]],
                 ordered=True, prefix_ok=True, key_columns=["product_name"], **kw)


Q25_COLS = ["product_name", "net_revenue_inr_2026", "net_revenue_inr_2025", "revenue_drop_inr"]
Q25_ROWS = [["Alpha", 700.0, 1000.0, 300.0], ["Beta", 800.0, 1000.0, 200.0], ["Gamma", 900.0, 1000.0, 100.0],
            ["Delta", 950.0, 1000.0, 50.0]]


def test_alias_q25_shape_positive_decline_column():
    ok, msg, kind = compare_results_detailed(q25_expected(), Q25_COLS, Q25_ROWS)
    assert ok and kind == "ok" and "alias" in msg and "revenue_decline_inr<-revenue_drop_inr" in msg


def test_alias_q28_shape_share_column_with_extra_amount_column():
    exp = table(["region", "revenue_share_pct"], [["East", 15.25], ["North", 33.38], ["South", 24.67], ["West", 26.7]],
                key_columns=["region"], tolerance={"abs": 0.06, "rel": 0.0})
    cols = ["region", "net_revenue_inr", "net_revenue_share_pct"]
    rows = [["North", 10769442.95, 33.38], ["West", 8615472.8, 26.7], ["South", 7958046.9, 24.67], ["East", 4919384.7, 15.25]]
    ok, msg, kind = compare_results_detailed(exp, cols, rows)
    assert ok and "revenue_share_pct<-net_revenue_share_pct (name hint agrees)" in msg


def test_alias_s1t3_wide_two_year_columns_with_extras():
    exp = table(["region", "revenue_2026_inr", "revenue_2025_inr"],
                [["East", 20.0, 14.0], ["North", 43.0, 35.0], ["South", 36.0, 23.0]], key_columns=["region"])
    cols = ["region", "net_revenue_inr_2026", "net_revenue_inr_2025", "net_revenue_inr_change", "net_revenue_inr_change_pct"]
    rows = [["North", 43.0, 35.0, 8.0, 22.9], ["South", 36.0, 23.0, 13.0, 56.5], ["East", 20.0, 14.0, 6.0, 42.9]]
    ok, msg, _ = compare_results_detailed(exp, cols, rows)
    assert ok and "alias" in msg


def test_alias_identity_column_matched_by_value():
    exp = table(["region", "share"], [["East", 10.0], ["West", 90.0]], key_columns=["region"])
    ok, msg, _ = compare_results_detailed(exp, ["area", "pct_of_total", "n"], [["west", 90.0, 1], ["east", 10.0, 2]])
    assert ok and "by value" in msg


def test_alias_name_hint_is_not_evidence_wrong_numbers_fail_as_wrong_result():
    rows = [["North", 10.0, 33.0], ["West", 8.0, 99.0]]
    exp = table(["region", "revenue_share_pct"], [["North", 33.38], ["West", 26.7]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp, ["region", "amount", "net_revenue_share_pct"], rows)
    assert not ok and kind == "wrong_result" and "values differ" in msg


def test_alias_hint_name_with_no_matching_values_is_not_used_when_unrelated():
    exp = table(["region", "x"], [["N", 1.0], ["S", 2.0]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp, ["region", "foo", "bar"], [["N", 5.0, 6.0], ["S", 7.0, 8.0]])
    assert not ok and kind == "wrong_columns"


def test_alias_partially_coinciding_column_fails():
    rows = [["Alpha", 700.0, 1000.0, 300.0], ["Beta", 800.0, 1000.0, 999.0], ["Gamma", 900.0, 1000.0, 100.0]]
    ok, msg, kind = compare_results_detailed(q25_expected(), Q25_COLS, rows)
    assert not ok and kind == "wrong_columns"


def test_alias_ambiguous_identical_columns_fail():
    cols = ["product_name", "drop_a", "drop_b"]
    rows = [["Alpha", 300.0, 300.0], ["Beta", 200.0, 200.0], ["Gamma", 100.0, 100.0]]
    ok, msg, kind = compare_results_detailed(q25_expected(), cols, rows)
    assert not ok and kind == "wrong_columns" and "ambiguous" in msg


def test_alias_wrong_sign_for_decline_fails():
    cols = ["product_name", "net_revenue_inr_2026", "net_revenue_inr_2025", "net_revenue_inr_change"]
    rows = [["Alpha", 700.0, 1000.0, -300.0], ["Beta", 800.0, 1000.0, -200.0], ["Gamma", 900.0, 1000.0, -100.0]]
    ok, msg, kind = compare_results_detailed(q25_expected(), cols, rows)
    assert not ok and kind in ("wrong_columns", "wrong_result")


def test_alias_wrong_order_when_ordered_fails_as_wrong_result():
    rows = [["Gamma", 900.0, 1000.0, 100.0], ["Beta", 800.0, 1000.0, 200.0], ["Alpha", 700.0, 1000.0, 300.0]]
    ok, msg, kind = compare_results_detailed(q25_expected(), Q25_COLS, rows)
    assert not ok and kind == "wrong_result" and "row 1 differs" in msg


def test_alias_missing_required_row_fails():
    rows = [r for r in Q25_ROWS if r[0] != "Beta"]
    ok, msg, kind = compare_results_detailed(q25_expected(), Q25_COLS, rows)
    assert not ok and kind == "wrong_result"


def test_alias_extra_row_fails_when_not_prefix_ok():
    exp = table(["region", "share"], [["N", 60.0], ["S", 40.0]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp, ["region", "pct"], [["N", 60.0], ["S", 40.0], ["E", 0.0]])
    assert not ok and kind == "wrong_result"
    exp3 = table(["region", "share"], [["N", 60.0], ["S", 40.0]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp3, ["region", "pct", "extra"], [["N", 60.0, 1], ["S", 40.0, 2], ["E", 0.0, 3]])
    assert not ok and kind == "wrong_result"


def test_alias_none_vs_zero_fails():
    exp = table(["region", "returns"], [["N", 0], ["S", 2]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp, ["region", "n_returned", "other"], [["N", None, 5], ["S", 2, 6]])
    assert not ok


def test_alias_never_reuses_one_column_for_two_expected_columns():
    exp = table(["region", "a", "b"], [["N", 5.0, 5.0], ["S", 7.0, 7.0]], key_columns=["region"])
    ok, msg, kind = compare_results_detailed(exp, ["region", "only", "z", "w"], [["N", 5.0, 1.0, 2.0], ["S", 7.0, 3.0, 4.0]])
    assert not ok and kind == "wrong_columns"


def test_alias_wrong_key_value_fails():
    rows = [["Alpha", 700.0, 1000.0, 300.0], ["Beta", 800.0, 1000.0, 200.0], ["Omega", 900.0, 1000.0, 100.0]]
    ok, msg, kind = compare_results_detailed(q25_expected(), Q25_COLS, rows)
    assert not ok


def test_exact_name_match_does_not_report_alias():
    ok, msg, _ = compare_results_detailed(q25_expected(), ["product_name", "revenue_decline_inr"], [["Alpha", 300.0], ["Beta", 200.0], ["Gamma", 100.0]])
    assert ok and "alias" not in msg
