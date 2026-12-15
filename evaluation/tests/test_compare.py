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
