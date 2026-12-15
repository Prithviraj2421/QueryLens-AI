"""Result comparison for the QueryLens benchmark.

``compare_results(expected, columns, rows) -> (ok, message)`` decides whether the table an agent
produced matches the verified expected table of a benchmark item.

Expected block (see benchmark_questions.json)::

    {"type": "scalar"|"table", "columns": [...], "rows": [[...]], "ordered": bool,
     "key_columns": [...], "tolerance": {"abs": 0.01, "rel": 0.0}, "prefix_ok": bool}

Rules
* Columns are matched by name (case-insensitive). If the expected names are not all present, we
  fall back to POSITION, but only when the actual result has exactly as many columns. Extra
  actual columns are allowed when all expected columns are found by name.
* Numbers: |a-b| <= max(abs, rel*|b|). Booleans are not numbers. ``None`` equals only ``None``.
* Strings: trimmed, whitespace-collapsed, case-insensitive. ISO dates/datetimes at midnight are
  normalised to YYYY-MM-DD; numeric-looking strings ("1,234.50") compare numerically to numbers.
* ``ordered`` true -> row i must match row i. False -> rows are matched as a multiset.
* ``prefix_ok`` (ranked "which X is highest?" questions): the actual result is ordered and may
  contain additional rows after the expected ones; only the leading rows are compared.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
from typing import Any

DEFAULT_TOLERANCE = {"abs": 0.01, "rel": 0.0}
_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:[T ]00:00:00(?:\.0+)?)?(?:Z)?$")
_NUM_RE = re.compile(r"^[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?$")

# failure kinds returned by compare_results_detailed
KIND_OK = "ok"
KIND_COLUMNS = "wrong_columns"
KIND_ROWS = "wrong_result"


def _norm(value: Any) -> Any:
    """Normalise a cell: None stays None, numbers become float, dates become ISO strings."""
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, _dt.datetime):
        return value.date().isoformat() if value.time() == _dt.time(0) else value.isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    text = " ".join(str(value).split())
    m = _DATE_RE.match(text)
    if m:
        return m.group(1)
    return text.casefold()


def _as_number(value: Any) -> float | None:
    if isinstance(value, float):
        return value
    if isinstance(value, str) and _NUM_RE.match(value):
        return float(value.replace(",", ""))
    return None


def values_equal(expected: Any, actual: Any, tol: dict[str, float]) -> bool:
    """Compare two cells under normalisation and tolerance. None only equals None."""
    e, a = _norm(expected), _norm(actual)
    if e is None or a is None:
        return e is None and a is None
    en, an = _as_number(e), _as_number(a)
    if en is not None and an is not None:
        if math.isnan(en) or math.isnan(an):
            return math.isnan(en) and math.isnan(an)
        return abs(en - an) <= max(tol["abs"], tol["rel"] * abs(en))
    return e == a


def _rows_equal(exp_row: list[Any], act_row: list[Any], tol: dict[str, float]) -> bool:
    return len(exp_row) == len(act_row) and all(values_equal(e, a, tol) for e, a in zip(exp_row, act_row))


def _fmt(row: list[Any]) -> str:
    return "(" + ", ".join("NULL" if v is None else repr(v) if isinstance(v, str) else str(v) for v in row) + ")"


def _map_columns(exp_cols: list[str], act_cols: list[str]) -> tuple[list[int] | None, str]:
    """Return indices into the actual columns for each expected column, or (None, reason)."""
    lowered = [c.casefold() for c in act_cols]
    idx: list[int] = []
    for name in exp_cols:
        key = name.casefold()
        if key in lowered:
            idx.append(lowered.index(key))
        else:
            idx = []
            break
    if len(idx) == len(exp_cols):
        return idx, "by name"
    if len(act_cols) == len(exp_cols):
        return list(range(len(exp_cols))), "by position"
    return None, (f"expected columns {exp_cols} not found in actual columns {act_cols} "
                  f"(positional fallback needs the same column count: {len(exp_cols)} vs {len(act_cols)})")


def compare_results_detailed(expected: dict, columns: list[str], rows: list[list]) -> tuple[bool, str, str]:
    """Like compare_results but also returns a failure kind: ok | wrong_columns | wrong_result."""
    etype = expected.get("type")
    if etype not in ("scalar", "table"):
        return False, f"expected type '{etype}' is not a result table; nothing to compare", KIND_ROWS
    tol = {**DEFAULT_TOLERANCE, **(expected.get("tolerance") or {})}
    exp_cols: list[str] = list(expected["columns"])
    exp_rows: list[list[Any]] = [list(r) for r in expected["rows"]]
    rows = [list(r) for r in rows]

    idx, how = _map_columns(exp_cols, list(columns))
    if idx is None:
        return False, how, KIND_COLUMNS
    projected = [[r[i] for i in idx] for r in rows]
    note = "" if how == "by name" else " (columns matched by position)"

    if etype == "scalar":
        if len(projected) != 1:
            return False, f"expected a single value, got {len(projected)} rows", KIND_ROWS
        if values_equal(exp_rows[0][0], projected[0][0], tol):
            return True, "match" + note, KIND_OK
        return False, f"scalar mismatch: expected {exp_rows[0][0]!r}, got {projected[0][0]!r}", KIND_ROWS

    prefix_ok = bool(expected.get("prefix_ok"))
    if prefix_ok:
        if len(projected) < len(exp_rows):
            return False, f"expected at least {len(exp_rows)} rows, got {len(projected)}", KIND_ROWS
        projected = projected[: len(exp_rows)]
    elif len(projected) != len(exp_rows):
        return False, (f"row count mismatch: expected {len(exp_rows)}, got {len(projected)}"
                       + _first_diff(exp_rows, projected, tol)), KIND_ROWS

    if expected.get("ordered") or prefix_ok:
        for i, (e, a) in enumerate(zip(exp_rows, projected)):
            if not _rows_equal(e, a, tol):
                return False, f"row {i + 1} differs: expected {_fmt(e)}, got {_fmt(a)}", KIND_ROWS
        return True, "match" + note, KIND_OK

    missing, unexpected = _multiset_diff(exp_rows, projected, tol)
    if not missing and not unexpected:
        return True, "match" + note, KIND_OK
    parts = _keyed_diff(expected, exp_cols, missing, unexpected)
    if missing and not parts:
        parts.append("missing rows: " + "; ".join(_fmt(r) for r in missing[:3]) + (" ..." if len(missing) > 3 else ""))
    if unexpected and not parts:
        parts.append("unexpected rows: " + "; ".join(_fmt(r) for r in unexpected[:3]) + (" ..." if len(unexpected) > 3 else ""))
    return False, " | ".join(parts), KIND_ROWS


def compare_results(expected: dict, columns: list[str], rows: list[list]) -> tuple[bool, str]:
    """Compare an actual result table with a benchmark ``expected`` block -> (passed, message)."""
    ok, message, _ = compare_results_detailed(expected, columns, rows)
    return ok, message


def _multiset_diff(exp_rows: list[list], act_rows: list[list], tol: dict[str, float]) -> tuple[list[list], list[list]]:
    """Greedy one-to-one matching; returns (expected rows never matched, actual rows never matched)."""
    remaining = list(act_rows)
    missing: list[list] = []
    for e in exp_rows:
        for j, a in enumerate(remaining):
            if _rows_equal(e, a, tol):
                del remaining[j]
                break
        else:
            missing.append(e)
    return missing, remaining


def _first_diff(exp_rows: list[list], act_rows: list[list], tol: dict[str, float]) -> str:
    missing, unexpected = _multiset_diff(exp_rows, act_rows, tol)
    bits = []
    if missing:
        bits.append(f"; e.g. missing {_fmt(missing[0])}")
    if unexpected:
        bits.append(f"; e.g. unexpected {_fmt(unexpected[0])}")
    return "".join(bits)


def _keyed_diff(expected: dict, exp_cols: list[str], missing: list[list], unexpected: list[list]) -> list[str]:
    """When key_columns are declared, pair mismatching rows by key for a readable diff.

    ``unexpected`` rows are already projected to the expected column order.
    """
    keys = [k for k in (expected.get("key_columns") or []) if k in exp_cols]
    if not keys or not missing or not unexpected:
        return []
    kpos = [exp_cols.index(k) for k in keys]

    def key_of(row: list) -> tuple:
        return tuple(_norm(row[i]) for i in kpos)

    by_key = {key_of(r): r for r in unexpected}
    parts = []
    for e in missing[:3]:
        a = by_key.get(key_of(e))
        if a is not None:
            parts.append(f"key {dict(zip(keys, (e[i] for i in kpos)))}: expected {_fmt(e)}, got {_fmt(a)}")
    return parts
