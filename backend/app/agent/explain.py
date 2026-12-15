"""Grounded explanations.

Principle: every number shown to the user is either a cell of the executed result or a
deterministic calculation over those cells (sum / max / min / share / change). The headline is
assembled from those facts by code, not free-form generation. Optional LLM narrative text is only
accepted if EVERY number in it can be matched to a fact or a result cell (``numeric_claims_grounded``).
Nothing here asserts causes: data describes *what*, never *why*.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Optional

from app.models.schemas import (
    ChartSpec, ColumnMeta, Explanation, Fact, ResultTable, SQLPlan, Verification,
)

NUMERIC_TYPES = {"number", "currency", "percent"}
_DATE_RE = re.compile(r"^\d{4}(-\d{2}(-\d{2})?)?$|^\d{4}-Q[1-4]$")


# --------------------------------------------------------------------------- formatting
def _indian_group(n: int) -> str:
    s = str(abs(n))
    if len(s) <= 3:
        out = s
    else:
        head, tail = s[:-3], s[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        out = ",".join(parts + [tail])
    return ("-" if n < 0 else "") + out


def fmt_inr(v: float) -> str:
    if abs(v) >= 1000:
        return "₹" + _indian_group(int(round(v)))
    return f"₹{v:,.2f}"


def fmt_number(v: float) -> str:
    if float(v).is_integer():
        return _indian_group(int(v))
    return f"{v:,.2f}"


def fmt_percent(v: float, decimals: int = 2) -> str:
    return f"{v:.{decimals}f}%"


def format_value(v: Any, col: ColumnMeta) -> str:
    if v is None:
        return "n/a"
    if col.type == "currency":
        return fmt_inr(float(v))
    if col.type == "percent":
        return fmt_percent(float(v))
    if col.type == "number":
        return fmt_number(float(v)) + (f" {col.unit}" if col.unit in ("units",) else "")
    return str(v)


def _is_date_like(values: list[Any]) -> bool:
    vals = [str(v) for v in values if v is not None]
    return bool(vals) and all(_DATE_RE.match(v) for v in vals)


# --------------------------------------------------------------------------- facts
@dataclass
class _Shape:
    label_idx: list[int]
    metric_idx: list[int]
    time_idx: Optional[int]


def _shape(table: ResultTable) -> _Shape:
    label_idx = [i for i, c in enumerate(table.columns) if c.type not in NUMERIC_TYPES]
    metric_idx = [i for i, c in enumerate(table.columns) if c.type in NUMERIC_TYPES]
    time_idx = None
    for i in label_idx:
        col_vals = [r[i] for r in table.rows]
        if table.columns[i].type == "date" or _is_date_like(col_vals):
            time_idx = i
            break
    return _Shape(label_idx, metric_idx, time_idx)


def _additive(col: ColumnMeta) -> bool:
    """Totals/shares only make sense for additive units (money, counts, units) - never for rates/averages."""
    name = col.name.lower()
    if col.type == "percent" or any(k in name for k in ("rate", "avg", "average", "aov", "pct", "percent", "share", "ratio", "per_")):
        return False
    # distinct-count style columns are not additive across groups (an order can span categories, a customer regions)
    if any(k in name for k in ("customer", "orders", "unique", "distinct")):
        return False
    return col.unit in ("INR", "units", "count") or col.type in ("currency",)


def _label(row: list[Any], idx: list[int]) -> str:
    return " / ".join(str(row[i]) for i in idx) if idx else ""


def build_facts(table: ResultTable, partial_set: bool) -> tuple[list[Fact], str, list[str]]:
    """Return (facts, headline, interpretation). All numbers derive from table.rows."""
    cols, rows = table.columns, table.rows
    sh = _shape(table)
    facts: list[Fact] = []
    interp: list[str] = []
    n = len(rows)
    if n == 0:
        return [], "The query ran successfully but returned no rows.", ["No rows matched the filters. This is not the same as zero."]

    # ---- single scalar row ------------------------------------------------------------
    if n == 1:
        r = rows[0]
        parts = []
        for i in sh.metric_idx:
            f = Fact(label=cols[i].label, value=None if r[i] is None else float(r[i]),
                     formatted=format_value(r[i], cols[i]), kind="value")
            facts.append(f)
            parts.append(f"{cols[i].label} is {f.formatted}")
        who = _label(r, sh.label_idx)
        if not sh.metric_idx:
            return facts, f"Result: {who}.", interp
        head = ("; ".join(parts)) + (f" for {who}" if who else "") + "."
        return facts, head, interp

    if not sh.metric_idx:
        interp.append("This is a detail listing without a numeric metric, so no totals are computed.")
        return facts, f"Returned {n} row{'s' if n != 1 else ''} across {len(cols)} columns.", interp

    m = sh.metric_idx[0]
    mc = cols[m]
    vals = [(i, r[m]) for i, r in enumerate(rows) if r[m] is not None]
    if not vals:
        return facts, f"{mc.label} is missing (null) for all {n} rows.", ["Null values are reported as missing, not zero."]
    numeric = [float(v) for _, v in vals]

    # ---- time series ------------------------------------------------------------------
    if sh.time_idx is not None:
        ordered = sorted(range(n), key=lambda i: str(rows[i][sh.time_idx]))
        grp = [_label(rows[i], [j for j in sh.label_idx if j != sh.time_idx]) for i in ordered]
        multi_series = len(set(grp)) > 1
        if not multi_series:
            seq = [(str(rows[i][sh.time_idx]), rows[i][m]) for i in ordered if rows[i][m] is not None]
            first_p, first_v = seq[0]
            last_p, last_v = seq[-1]
            peak_p, peak_v = max(seq, key=lambda t: float(t[1]))
            low_p, low_v = min(seq, key=lambda t: float(t[1]))
            facts += [
                Fact(label=f"{mc.label} in {first_p}", value=float(first_v), formatted=format_value(first_v, mc), kind="value"),
                Fact(label=f"{mc.label} in {last_p}", value=float(last_v), formatted=format_value(last_v, mc), kind="value"),
                Fact(label=f"Peak period ({peak_p})", value=float(peak_v), formatted=format_value(peak_v, mc), kind="max"),
                Fact(label=f"Lowest period ({low_p})", value=float(low_v), formatted=format_value(low_v, mc), kind="min"),
            ]
            head = (f"{mc.label} was {format_value(first_v, mc)} in {first_p} and {format_value(last_v, mc)} in {last_p}; "
                    f"the peak was {format_value(peak_v, mc)} in {peak_p}.")
            if float(first_v) != 0 and len(seq) > 1:
                chg = (float(last_v) - float(first_v)) / abs(float(first_v)) * 100
                facts.append(Fact(label=f"Change {first_p} to {last_p}", value=chg, formatted=f"{chg:+.1f}%", kind="change"))
                head += f" That is a change of {chg:+.1f}% between the first and last period shown."
            if _additive(mc) and not partial_set:
                tot = sum(float(v) for _, v in seq)
                facts.append(Fact(label=f"Total across {len(seq)} periods", value=tot, formatted=format_value(tot, mc), kind="total"))
            interp.append("Period-to-period movement is arithmetic on the returned values; the data does not state why it moved.")
            return facts, head, interp

    # ---- categorical / generic grouped ------------------------------------------------
    best_i = max(vals, key=lambda t: float(t[1]))[0]
    low_i = min(vals, key=lambda t: float(t[1]))[0]
    best, low = rows[best_i], rows[low_i]
    best_l, low_l = _label(best, sh.label_idx), _label(low, sh.label_idx)
    facts.append(Fact(label=f"Highest ({best_l})", value=float(best[m]), formatted=format_value(best[m], mc), kind="max"))
    facts.append(Fact(label=f"Lowest ({low_l})", value=float(low[m]), formatted=format_value(low[m], mc), kind="min"))
    facts.append(Fact(label="Rows returned", value=float(n), formatted=str(n), kind="count"))
    head = f"{mc.label} is highest for {best_l} at {format_value(best[m], mc)}"
    if partial_set:
        head += f" among the {n} rows returned"
        interp.append("The result is limited to the rows shown (a top-N or truncated set), so no overall total or share is computed.")
    elif _additive(mc) and n > 1:
        tot = sum(numeric)
        facts.append(Fact(label="Total", value=tot, formatted=format_value(tot, mc), kind="total"))
        if tot > 0 and float(best[m]) >= 0:
            share = float(best[m]) / tot * 100
            facts.append(Fact(label=f"Share held by {best_l}", value=share, formatted=fmt_percent(share, 1), kind="share"))
            head += f", {fmt_percent(share, 1)} of the {format_value(tot, mc)} total"
        head += f"; lowest is {low_l} at {format_value(low[m], mc)}"
    elif n > 1:
        head += f"; lowest is {low_l} at {format_value(low[m], mc)}"
    head += "."
    interp.append("This describes what the data shows; it does not by itself establish why the differences exist.")
    return facts, head, interp


# --------------------------------------------------------------------------- verification
_NUM_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")


def _numbers_in(text: str) -> list[float]:
    out = []
    for tok in _NUM_RE.findall(text):
        try:
            out.append(float(tok.replace(",", "")))
        except ValueError:
            continue
    return out


def _grounding_pool(table: ResultTable, facts: list[Fact]) -> list[float]:
    pool: list[float] = []
    for f in facts:
        pool += _numbers_in(f.formatted)
        if f.value is not None:
            pool.append(float(f.value))
    for r in table.rows:
        for v in r:
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                pool.append(float(v))
            elif isinstance(v, str):
                pool += _numbers_in(v)      # e.g. '2026-03' month labels contain numbers
    return pool


def numeric_claims_grounded(text: str, table: ResultTable, facts: list[Fact], extra: str = "") -> tuple[bool, str]:
    """True only if every number in `text` can be matched to a result cell or a derived fact."""
    pool = _grounding_pool(table, facts) + _numbers_in(extra)
    bad = []
    for x in _numbers_in(text):
        if not any(abs(x - p) <= max(0.051, abs(p) * 0.0006) for p in pool):   # rounding tolerance for displayed values
            bad.append(x)
    if bad:
        return False, f"{len(bad)} number(s) not traceable to the result: {bad[:3]}"
    return True, f"all {len(_numbers_in(text))} number(s) in the statement were matched to result cells or derived facts"


def recompute_checks(table: ResultTable, facts: list[Fact]) -> list[Verification]:
    """Independently recompute key facts from raw rows with a different code path than build_facts."""
    checks: list[Verification] = []
    sh = _shape(table)
    if not sh.metric_idx or not table.rows:
        return checks
    m = sh.metric_idx[0]
    column = [r[m] for r in table.rows if r[m] is not None]
    by_kind = {f.kind: f for f in facts}
    if "total" in by_kind and column:
        ok = abs(sum(float(x) for x in column) - float(by_kind["total"].value or 0)) < 0.005 * max(1, len(column))
        checks.append(Verification(name="total_recomputed", passed=ok, detail="Sum of the returned metric column recomputed from the rows and compared with the reported total."))
    if "max" in by_kind and column:
        ok = abs(max(float(x) for x in column) - float(by_kind["max"].value or 0)) < 1e-9
        checks.append(Verification(name="maximum_recomputed", passed=ok, detail="Highest value re-derived from the rows and compared with the reported maximum."))
    return checks


def build_explanation(plan: SQLPlan, table: ResultTable, chart: Optional[ChartSpec], sql: str,
                      assumptions: list[str], caveats: list[str]) -> Explanation:
    partial = table.truncated or bool(re.search(r"\blimit\s+\d+", sql, re.I))
    facts, head, interp = build_facts(table, partial)
    verifs: list[Verification] = []
    if table.rows:
        verifs += recompute_checks(table, facts)
        ok, detail = numeric_claims_grounded(head, table, facts, extra=" ".join(c.label for c in table.columns))
        verifs.append(Verification(name="numeric_claims_grounded", passed=ok, detail=detail))
    if chart is not None and chart.type not in ("table", "kpi", "empty"):
        ok = len(chart.data) == len(table.rows)
        verifs.append(Verification(name="chart_matches_table", passed=ok,
                                   detail=f"Chart plots {len(chart.data)} points; the result table has {len(table.rows)} rows."))
    caveats = list(caveats)
    if table.truncated:
        caveats.append(f"Result truncated to the first {table.row_limit} rows; totals cover only these rows.")
    if re.search(r"\b2026\b", (plan.time_period or "") + " " + (plan.comparison or "") + " " + plan.resolved_question) \
            and (plan.comparison or "2025" in plan.resolved_question):
        caveats.append("2026 data runs to 2026-11-30 (11 months), so comparisons with full-year 2025 are not like-for-like.")
    if any(v for v in verifs if not v.passed):
        head = f"Returned {len(table.rows)} row(s). Automatic number checks failed, so only the raw result table should be relied on."
    return Explanation(answer=head, facts=facts, interpretation=interp, assumptions=list(plan.assumptions) + assumptions,
                       caveats=caveats, query_explanation=plan.query_explanation, verifications=verifs,
                       narrative_source="deterministic")
