"""Deterministic chart selection: column typing (infer_columns) and chart specification (build_chart).

No LLM is involved. The chart `data` is always a verbatim copy of the result rows (never recomputed),
rows are never silently dropped, and NULLs stay NULL (never converted to 0).
"""
from __future__ import annotations

import re
from typing import Any

from app.models.schemas import ChartSpec, ColumnMeta

MAX_CHART_POINTS = 200          # more points than this still returned, but with a warning
MAX_SERIES = 12                 # more distinct series than this is unreadable as lines -> table
MAX_BAR_CATEGORIES = 6          # <= this (and short labels) -> vertical bar, else horizontal bar
MAX_CATEGORIES_FOR_CHART = 30   # beyond this a categorical result is a listing, not a chart
MAX_DONUT_SLICES = 6
SHORT_LABEL_CHARS = 14
MAX_COLUMNS_FOR_CHART = 8       # wider results are detail tables

_DATE_PATTERNS = (
    re.compile(r"^\d{4}$"),                    # year
    re.compile(r"^\d{4}-\d{2}$"),              # month
    re.compile(r"^\d{4}-\d{2}-\d{2}([ T].*)?$"),  # date / timestamp
    re.compile(r"^\d{4}-Q[1-4]$"),             # quarter
)
_ISO_ONLY = _DATE_PATTERNS[1:]                 # patterns that are unambiguous even without a date-like name
_DATE_NAME = re.compile(r"(^|_)(date|month|year|quarter|week|day)($|_)")
_PERCENT_NAME = re.compile(r"rate|percent|pct|share")
_COUNT_NAME = re.compile(r"count|^num_|number_of")
_UNITS_NAME = re.compile(r"units|quantity|qty")
_CURRENCY_NAME = re.compile(r"_inr$|revenue|sales|profit|discount|refund|payment|aov|cogs|price|cost|amount|order_value")
_NON_ADDITIVE_NAME = re.compile(r"avg|average|aov|mean|median|rate|ratio|price|per_")
_LABEL_WORDS = {"aov": "AOV", "id": "ID", "cogs": "COGS", "inr": "INR", "pct": "%"}
_TIME_PREFIX = re.compile(r"^order_(month|year|quarter|date)$")


# ----------------------------------------------------------------------------- helpers
def _label(name: str) -> str:
    base = name
    if _TIME_PREFIX.match(base):
        base = base[len("order_"):]
    if base.endswith("_inr"):
        base = base[:-4]
    return " ".join(_LABEL_WORDS.get(w, w.capitalize()) for w in base.split("_") if w)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _looks_like_date(v: Any, strict_year: bool) -> bool:
    if isinstance(v, int) and not isinstance(v, bool):
        return strict_year and 1900 <= v <= 2200
    if not isinstance(v, str):
        return False
    return any(p.match(v) for p in _DATE_PATTERNS)


def _numeric_meta(name: str) -> tuple[str, str | None]:
    """(type, unit) for a numeric column, decided by its name."""
    n = name.lower()
    if _PERCENT_NAME.search(n):
        return "percent", "%"
    if _UNITS_NAME.search(n):
        return "number", "units"
    if _COUNT_NAME.search(n):
        return "number", "count"
    if _CURRENCY_NAME.search(n):
        return "currency", "INR"
    return "number", None


def infer_columns(columns: list[str], rows: list[list], metric_units: dict[str, str] | None = None) -> list[ColumnMeta]:
    """Classify each result column as number/currency/percent/date/text from its name and its values.

    metric_units (column name -> unit, e.g. from the business dictionary) wins over name heuristics.
    """
    metric_units = metric_units or {}
    metas: list[ColumnMeta] = []
    for i, name in enumerate(columns):
        values = [r[i] for r in rows if i < len(r) and r[i] is not None]
        lname = name.lower()
        date_named = bool(_DATE_NAME.search(lname))
        year_named = bool(re.search(r"(^|_)year$", lname))
        all_numeric = bool(values) and all(_is_num(v) for v in values)
        label = _label(name)

        if name in metric_units and (all_numeric or not values):
            unit = metric_units[name]
            ctype = {"INR": "currency", "percent": "percent", "%": "percent"}.get(unit, "number")
            metas.append(ColumnMeta(name=name, label=label, type=ctype,
                                    unit="%" if unit == "percent" else unit))
            continue

        if date_named and values and all(_looks_like_date(v, strict_year=year_named) for v in values):
            metas.append(ColumnMeta(name=name, label=label, type="date"))
        elif date_named and not values:
            metas.append(ColumnMeta(name=name, label=label, type="date"))
        elif (not date_named and values and all(isinstance(v, str) for v in values)
              and all(any(p.match(v) for p in _ISO_ONLY) for v in values)):
            metas.append(ColumnMeta(name=name, label=label, type="date"))
        elif lname.endswith("_id") or lname == "id":
            metas.append(ColumnMeta(name=name, label=label, type="text"))  # identifiers are labels, not measures
        elif all_numeric:
            ctype, unit = _numeric_meta(name)
            metas.append(ColumnMeta(name=name, label=label, type=ctype, unit=unit))  # type: ignore[arg-type]
        elif not values and (_PERCENT_NAME.search(lname) or _UNITS_NAME.search(lname)
                             or _COUNT_NAME.search(lname) or _CURRENCY_NAME.search(lname)):
            ctype, unit = _numeric_meta(name)  # all-NULL column: fall back to the name
            metas.append(ColumnMeta(name=name, label=label, type=ctype, unit=unit))  # type: ignore[arg-type]
        else:
            metas.append(ColumnMeta(name=name, label=label, type="text"))
    return metas


# ----------------------------------------------------------------------------- chart building
def _time_key(v: Any) -> str:
    """Sortable key: ISO dates, YYYY-MM, YYYY-Qn all sort lexicographically; ints are zero-padded; NULL last."""
    if v is None:
        return "￿"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{int(v):04d}"
    return str(v)


def _y_format(ms: list[ColumnMeta], rows: list[list], idx: dict[str, int]) -> str:
    if any(m.type == "currency" for m in ms):
        return "currency"
    if any(m.type == "percent" for m in ms):
        return "percent"
    if any(m.unit in ("units", "count") for m in ms):
        return "integer"
    vals = [rows[r][idx[m.name]] for m in ms for r in range(len(rows)) if rows[r][idx[m.name]] is not None]
    return "integer" if vals and all(isinstance(v, int) for v in vals) else "number"


def _join_labels(labels: list[str]) -> str:
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def _unit_suffix(ms: list[ColumnMeta]) -> str:
    units = {m.unit for m in ms if m.unit}
    return f" ({next(iter(units))})" if len(units) == 1 and next(iter(units)) in ("INR", "%") else ""


def build_chart(columns: list[ColumnMeta], rows: list[list], intent: str = "", chart_hint: str = "auto",
                truncated: bool = False, title: str = "") -> ChartSpec:
    names = [c.name for c in columns]
    idx = {n: i for i, n in enumerate(names)}
    for r in rows:
        if len(r) != len(columns):
            raise ValueError(f"row has {len(r)} values but {len(columns)} columns were declared")

    warnings: list[str] = []
    if truncated:
        warnings.append(f"Result truncated to {len(rows)} rows")

    def spec(kind: str, reason: str, *, x: str | None = None, y: list[str] | None = None, series: str | None = None,
             data_rows: list[list] | None = None, ttl: str = "") -> ChartSpec:
        used = [c for c in columns if c.name in ([x] if x else []) + (y or []) + ([series] if series else [])]
        out_rows = rows if data_rows is None else data_rows
        ws = list(warnings)
        check_cols = columns if kind == "table" else used
        for c in check_cols:
            n_null = sum(1 for r in out_rows if r[idx[c.name]] is None)
            if n_null:
                ws.append(f"{n_null} null value(s) in '{c.label}' are kept as missing values, not converted to 0")
        if kind not in ("table", "kpi", "empty") and len(out_rows) > MAX_CHART_POINTS:
            ws.append(f"Chart has {len(out_rows)} points (more than {MAX_CHART_POINTS}); it may be hard to read - "
                      "consider narrowing the question")
        ymeta = [c for c in columns if c.name in (y or [])]
        xmeta = next((c for c in columns if c.name == x), None)
        shown_cols = columns if kind == "table" else used
        data = [{c.name: r[idx[c.name]] for c in (columns if kind == "table" else shown_cols)} for r in out_rows]
        return ChartSpec(
            type=kind, title=title or ttl or "Query results", x=x, y=y or [], series=series,
            x_label=xmeta.label if xmeta else None,
            y_label=(_join_labels([m.label for m in ymeta]) + _unit_suffix(ymeta)) if ymeta else None,
            y_format=_y_format(ymeta, out_rows, idx) if ymeta else "number",  # type: ignore[arg-type]
            data=data, reason=reason, warnings=ws,
        )

    # --- empty
    if not rows:
        reason = "The query returned no rows, so there is nothing to chart."
        return spec("empty", reason)

    time_cols = [c for c in columns if c.type == "date"]
    text_cols = [c for c in columns if c.type == "text"]
    measures = [c for c in columns if c.type in ("number", "currency", "percent")]
    hint = (chart_hint or "auto").lower()
    intent_l = (intent or "").lower()
    notes: list[str] = []   # prefix explaining a hint that could not be honoured

    def table(why: str) -> ChartSpec:
        nonlocal reason
        reason = " ".join(notes + [why])
        return spec("table", reason, ttl="Query results")

    reason = ""
    if hint == "table":
        return table("A table was requested for this result.")

    # --- single value
    if len(rows) == 1 and len(measures) == 1 and len(columns) <= 3:
        m = measures[0]
        reason = f"A single value ({m.label}) is best shown as a headline number."
        return spec("kpi", reason, y=[m.name], ttl=m.label)

    if len(columns) > MAX_COLUMNS_FOR_CHART or (len(text_cols) >= 3):
        return table("The result has many columns or text fields, which read best as a table.")
    if not measures:
        return table("There is no numeric column to plot, so the rows are shown as a table.")

    def mixed_units(ms: list[ColumnMeta]) -> bool:
        return len({(m.type, m.unit) for m in ms}) > 1

    # --- time dimension
    if time_cols and len(rows) > 1:
        # the finest-grained time column (most distinct values) is the axis
        tcol = max(time_cols, key=lambda c: len({r[idx[c.name]] for r in rows}))
        if len(time_cols) > 1:
            notes.append(f"Several date columns were returned; '{tcol.label}' is used as the time axis.")
        order = sorted(range(len(rows)), key=lambda i: _time_key(rows[i][idx[tcol.name]]))  # stable
        sorted_rows = [rows[i] for i in order]
        reordered = order != list(range(len(rows)))
        order_note = " Points are sorted chronologically." if reordered else ""
        null_x = sum(1 for r in rows if r[idx[tcol.name]] is None)
        if null_x:
            warnings.append(f"{null_x} row(s) have no value for '{tcol.label}' and are listed last")

        if len(text_cols) == 1 and len(measures) == 1:
            s = text_cols[0]
            n_series = len({r[idx[s.name]] for r in rows})
            if n_series <= MAX_SERIES:
                m = measures[0]
                reason = " ".join(notes) + (" " if notes else "") + (
                    f"{m.label} over time ({tcol.label}) split by {s.label} gives one line per {s.label}; "
                    f"data stays in long format.{order_note}")
                return spec("multi_line", reason, x=tcol.name, y=[m.name], series=s.name, data_rows=sorted_rows,
                            ttl=f"{m.label} by {tcol.label} and {s.label}")
            return table(f"{n_series} series would be unreadable as lines, so a table is shown.")
        if text_cols:
            return table("A time axis combined with several categories or metrics is clearer as a table.")
        if len(measures) == 1:
            m = measures[0]
            if hint == "bar":
                reason = f"Bars were requested for {m.label} per {tcol.label}.{order_note}"
                return spec("bar", reason, x=tcol.name, y=[m.name], data_rows=sorted_rows,
                            ttl=f"{m.label} by {tcol.label}")
            reason = " ".join(notes) + (" " if notes else "") + (
                f"{m.label} over time ({tcol.label}) is a trend, so a line chart is used.{order_note}")
            return spec("line", reason, x=tcol.name, y=[m.name], data_rows=sorted_rows,
                        ttl=f"{m.label} by {tcol.label}")
        if mixed_units(measures):
            return table("The metrics use different units, so they cannot share one axis; a table is shown.")
        reason = " ".join(notes) + (" " if notes else "") + (
            f"Several metrics in the same unit over time ({tcol.label}) are drawn as lines on one axis.{order_note}")
        return spec("multi_line", reason, x=tcol.name, y=[m.name for m in measures], data_rows=sorted_rows,
                    ttl=f"{_join_labels([m.label for m in measures])} by {tcol.label}")

    # --- one categorical dimension
    if len(text_cols) == 1 and not time_cols or (len(text_cols) == 1 and time_cols and len(rows) == 1):
        cat = text_cols[0]
        n_cat = len({r[idx[cat.name]] for r in rows})
        cat_ttl_tail = f" by {cat.label}"
        if hint == "scatter" and len(measures) >= 2:
            if len(measures) > 2:
                warnings.append("More than two numeric columns: only the first two are plotted")
            x, y = measures[0], measures[1]
            reason = f"A scatter plot was requested to compare {x.label} with {y.label} for each {cat.label}."
            return spec("scatter", reason, x=x.name, y=[y.name], ttl=f"{y.label} vs {x.label}")
        if n_cat > MAX_CATEGORIES_FOR_CHART:
            return table(f"{n_cat} categories are too many to chart readably; a table is shown.")
        if len(measures) == 1:
            m = measures[0]
            values = [r[idx[m.name]] for r in rows]
            wants_share = hint == "donut" or any(k in intent_l for k in ("distribution", "share", "composition", "proportion"))
            if wants_share:
                ok, why = _donut_ok(m, values, n_cat, len(rows))
                if ok:
                    reason = (f"The question asks for a share of the whole, and {m.label} is additive over "
                              f"{n_cat} {cat.label} categories, so a donut is used.")
                    return spec("donut", reason, x=cat.name, y=[m.name], ttl=f"{m.label}{cat_ttl_tail}")
                notes.append(f"A donut was not used because {why}.")
            max_len = max(len(str(r[idx[cat.name]])) for r in rows)
            short = n_cat <= MAX_BAR_CATEGORIES and max_len <= SHORT_LABEL_CHARS
            kind = "bar" if short else "hbar"
            reason = " ".join(notes + [
                f"Comparing {m.label} across {n_cat} {cat.label} values: "
                + ("few categories with short labels, so vertical bars are used."
                   if short else "many categories or long labels, so horizontal bars are used.")])
            return spec(kind, reason, x=cat.name, y=[m.name], ttl=f"{m.label}{cat_ttl_tail}")
        if mixed_units(measures):
            return table("The metrics use different units, so they cannot share one axis; a table is shown.")
        max_len = max(len(str(r[idx[cat.name]])) for r in rows)
        short = n_cat <= MAX_BAR_CATEGORIES and max_len <= SHORT_LABEL_CHARS
        kind = "bar" if short else "hbar"
        reason = (f"{len(measures)} metrics in the same unit across {n_cat} {cat.label} values are shown as "
                  f"grouped {'vertical' if short else 'horizontal'} bars.")
        return spec(kind, reason, x=cat.name, y=[m.name for m in measures],
                    ttl=f"{_join_labels([m.label for m in measures])}{cat_ttl_tail}")

    # --- numeric only (no categorical, no time)
    if not text_cols and not time_cols:
        if len(measures) == 2 or (hint == "scatter" and len(measures) >= 2):
            if len(measures) > 2:
                warnings.append("More than two numeric columns: only the first two are plotted")
            x, y = measures[0], measures[1]
            reason = (f"Two numeric columns with no category or time axis: a scatter plot shows how "
                      f"{y.label} relates to {x.label}.")
            return spec("scatter", reason, x=x.name, y=[y.name], ttl=f"{y.label} vs {x.label}")
        return table("There is no category or time axis to plot against, so a table is shown.")

    if hint == "scatter" and len(measures) >= 2:
        x, y = measures[0], measures[1]
        reason = f"A scatter plot was requested to compare {x.label} with {y.label}."
        return spec("scatter", reason, x=x.name, y=[y.name], ttl=f"{y.label} vs {x.label}")
    return table("This result shape does not map to a single clear chart, so it is shown as a table.")


def _donut_ok(m: ColumnMeta, values: list[Any], n_cat: int, n_rows: int) -> tuple[bool, str]:
    """A donut is only honest for a non-negative, additive metric over few distinct categories."""
    if n_cat > MAX_DONUT_SLICES:
        return False, f"there are {n_cat} categories (max {MAX_DONUT_SLICES})"
    if n_cat != n_rows:
        return False, "category labels repeat"
    if any(v is None for v in values):
        return False, "some values are missing"
    if any(v < 0 for v in values):
        return False, "some values are negative"
    name = m.name.lower()
    if m.type == "percent":
        # a share column is additive only if it really sums to ~100
        if "share" in name and abs(sum(values) - 100) <= 1:
            return True, ""
        return False, f"{m.label} is a rate, not additive across categories"
    if m.unit in ("INR", "units", "count") and not _NON_ADDITIVE_NAME.search(name):
        return True, ""
    return False, f"{m.label} is not an additive metric"
