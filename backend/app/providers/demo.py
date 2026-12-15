"""Deterministic rule-based planner ("demo rules" mode).

What it IS
  A compositional, rule-based Text-to-SQL baseline. It parses a question into slots (metric(s),
  dimension(s), filters, time period, ranking, trend / comparison / share flags), resolves
  follow-ups from the structured ConversationContext, and assembles SQL from those slots. The SQL
  only touches the approved views (v_sales_lines, v_orders) and, where a question needs counts the
  views do not carry, the base tables orders / payments / customers (with stores joined for region) and products (list price only).
  Sales money metrics are never computed from raw paise tables, and every value that ends up in SQL comes
  from a closed vocabulary (the catalogue read from the database / schema constants), never from
  the user's text, so the planner cannot be used to inject SQL.

What it CAN do (each covered by tests that run the SQL and compare with independent SQL over base tables)
  * metric x dimension(s) x filters x period, top / bottom N (N honoured exactly, also "which 5 states", "the 3 largest ...");
    a list question without N ("list Electronics products by revenue") returns every matching row; ties sort by label.
  * several metrics with one dimension ("revenue and gross profit by category" groups by category only).
  * customer rankings/listings show customer_name next to customer_id (per-customer pre-aggregation, then a 1:1 name lookup).
  * share of total (`<metric>_share_pct`), month-over-month growth, two-period comparison (`<metric>_<year>` columns + change).
  * largest decline / growth / change between two periods by product, category, region, customer ...: conditional
    aggregation per entity, B minus A, absent period = 0, ordered by the change (decline ascending, growth descending).
  * "the N largest/smallest orders (online, in 2026) by order value" lists orders from v_orders; "most expensive / cheapest
    products" ranks the catalogue by list price (products.unit_price_paise).
  * repeat customer rate as a single metric ("what percentage of purchasing customers are repeat customers").
  * refunds (sum of refund_inr), discount rate (discounts / gross sales x 100), return records (rows of the returns table),
    "revenue after removing returns" (net sales, refunds, net revenue side by side), customers by signup date ("created in 2025").
  * ordering words ("highest first", "from highest to lowest") sort the whole list; only top/bottom/N limits rows.
  * follow-ups (precedence question > context, see app/context/manager.py): filter-only, metric, period, grouping changes,
    comparison, "that region" / "the best|lowest region" (from the last complete ranking), "drop the filter", kept top-N size.

What it is NOT
  It is not a language model. It understands a bounded vocabulary: the metrics of the business
  dictionary (+ a few extras such as units sold, cancelled orders, registered customers), a fixed
  set of dimensions (region, category, subcategory, product, store, channel, customer segment,
  state, month/quarter/year, payment method), years / months / quarters / ISO ranges / "last year"
  style periods relative to the data window end (2026-11-30), top/bottom-N, trends, shares and
  period-over-period comparison. It refuses to answer a different question than the one asked:
    - status "unsupported" for measures/breakdowns it cannot map (averages, per-X ratios, forecasts, "why", price combined with
      other measures or periods, marketing spend, salary, email, phone number, ratings, cost, "by <unknown word>", numeric
      thresholds such as "more than 2 orders", rankings of individual months by their change), also for write requests
      and prompt-injection attempts;
    - status "clarify" for vague superlatives with no metric ("the best products", "top performers"), change questions
      without two periods, head-counts of repeat customers, "most expensive orders".
  It also refuses (clarify / unsupported) instead of guessing when: a period lies outside the data window of the source
  (orders 2025-01..2026-11, signups from 2023), a comparison needs such a period, a qualifier word of the question was consumed
  by no metric / dimension / filter / period rule (_guard_unconsumed; a conservative stop-list, so unusual phrasings of ordinary
  questions can be refused), customer contact fields, 'deleted' orders, revenue restricted by customer signup date, profit vs revenue mix-ups.
  Known gaps: no HAVING-style thresholds, no per-entity averages, no ranking of orders by category/product (v_orders has none),
  list price is today's catalogue price (no history), customer names are not unique keys (ties sort by name then id).
  Follow-ups work from the structured context only (no chat history).
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from pydantic import ValidationError

from app.context.manager import looks_like_followup
from app.models.schemas import ConversationContext, FilterSpec, SQLPlan
from app.providers.base import ProviderError

DATA_START = date(2025, 1, 1)
DATA_END = date(2026, 11, 30)   # last order date in the dataset ("today" for relative periods)
DEFAULT_LIMIT = 10
MAX_LIMIT = 100


class _Stop(Exception):
    """Internal control flow: end planning with a clarify / unsupported plan."""

    def __init__(self, status: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# =============================================================================== tokenising
def _stem(tok: str) -> str:
    """Very light plural stemming applied identically to the question and to vocabulary phrases."""
    if tok.isdigit() or len(tok) <= 3:
        return tok
    if tok.endswith("ies") and len(tok) > 4:
        return tok[:-3] + "y"
    if tok.endswith(("ss", "us", "is")):
        return tok
    return tok[:-1] if tok.endswith("s") else tok


_TOKEN_RE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{4}-\d{2}(?!\d)|[a-z0-9]+")


def _raw_tokens(text: str) -> list[str]:
    t = text.lower().replace("&", " and ").replace("’", "'")
    t = re.sub(r"(\w)'s\b", r"\1s", t).replace("'", "")
    return _TOKEN_RE.findall(t)


def _tokens(text: str) -> tuple[list[str], list[str]]:
    raw = _raw_tokens(text)
    return raw, [_stem(x) for x in raw]


def _phrase(text: str) -> tuple[str, ...]:
    return tuple(_stem(x) for x in _raw_tokens(text))


def _lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


# =============================================================================== vocabulary
REGIONS = ["North", "South", "East", "West"]
SEGMENTS = ["Consumer", "Premium", "Small Business"]
CHANNELS = ["online", "offline"]
PAYMENT_METHODS = ["UPI", "Credit Card", "Debit Card", "Net Banking", "Wallet", "Cash on Delivery"]
# Fallbacks used only when the dataset file is not available to read the catalogue from.
_FALLBACK = {
    "category": ["Beauty", "Electronics", "Fashion", "Grocery", "Home & Kitchen", "Sports"],
    "subcategory": ["Smartphones", "Laptops", "Audio", "Wearables", "Accessories", "Men's Wear", "Women's Wear",
                    "Footwear", "Kids' Wear", "Cookware", "Furniture", "Decor", "Appliances", "Staples", "Snacks",
                    "Beverages", "Skincare", "Haircare", "Fragrance", "Fitness", "Outdoor", "Team Sports"],
    "customer_state": [],
}
_STORE_WORDS = {"store", "outlet", "flagship", "mall", "shop"}


@dataclass
class Vocab:
    values: dict[str, list[str]]              # field -> display values
    store_cities: dict[str, str]              # city -> store_name
    windows: dict[str, tuple[date, date]] = field(default_factory=dict)   # source name -> (first, last) date present

    def canonical(self, field_name: str, value: str) -> Optional[str]:
        for v in self.values.get(field_name, []):
            if v.lower() == value.strip().lower():
                return v
        return None


def load_vocab(db_path: Optional[Path]) -> Vocab:
    values: dict[str, list[str]] = {
        "region": list(REGIONS), "customer_segment": list(SEGMENTS), "channel": list(CHANNELS),
        "payment_method": list(PAYMENT_METHODS),
        "category": list(_FALLBACK["category"]), "subcategory": list(_FALLBACK["subcategory"]),
        "customer_state": list(_FALLBACK["customer_state"]), "product_name": [], "store_name": [],
    }
    cities: dict[str, str] = {}
    windows: dict[str, tuple[date, date]] = {n: (DATA_START, DATA_END) for n in ("lines", "orders", "orders_all", "payments", "returns")}
    windows["customers"] = (date(2023, 1, 1), date(2026, 10, 31))
    if db_path is not None and Path(db_path).exists():
        con = sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro", uri=True)
        try:
            def col(sql: str) -> list[str]:
                return [r[0] for r in con.execute(sql).fetchall()]
            values["category"] = col("SELECT DISTINCT category FROM products ORDER BY 1")
            values["subcategory"] = col("SELECT DISTINCT subcategory FROM products ORDER BY 1")
            values["product_name"] = col("SELECT product_name FROM products ORDER BY 1")
            values["customer_state"] = col("SELECT DISTINCT state FROM customers ORDER BY 1")
            stores = con.execute("SELECT store_name, city FROM stores ORDER BY store_id").fetchall()
            values["store_name"] = [s[0] for s in stores]
            cities = {s[1]: s[0] for s in stores}
            for name, sql in (("lines", "SELECT MIN(order_date), MAX(order_date) FROM orders WHERE order_status = 'completed'"),
                              ("orders", "SELECT MIN(order_date), MAX(order_date) FROM orders WHERE order_status = 'completed'"),
                              ("orders_all", "SELECT MIN(order_date), MAX(order_date) FROM orders"),
                              ("payments", "SELECT MIN(payment_date), MAX(payment_date) FROM payments"),
                              ("returns", "SELECT MIN(return_date), MAX(return_date) FROM returns"),
                              ("customers", "SELECT MIN(signup_date), MAX(signup_date) FROM customers")):
                lo, hi = con.execute(sql).fetchone()
                if lo and hi:      # the real extent of the data: periods outside it are refused, not answered with zeros / NULL
                    windows[name] = (date.fromisoformat(str(lo)[:10]), date.fromisoformat(str(hi)[:10]))
        finally:
            con.close()
    return Vocab(values, cities, windows)


# =============================================================================== SQL building blocks
def _case(x: str, *conds: Optional[str]) -> str:
    cs = [c for c in conds if c]
    return x if not cs else f"CASE WHEN {' AND '.join(cs)} THEN {x} END"


def _cnt(*conds: Optional[str]) -> str:
    cs = [c for c in conds if c]
    return "COUNT(*)" if not cs else f"COUNT({_case('1', *cs)})"


Builder = Callable[[Optional[str]], str]


def _sum2(col: str) -> Builder:
    return lambda c: f"ROUND(SUM({_case(col, c)}), 2)"


def _sum0(col: str) -> Builder:
    return lambda c: f"SUM({_case(col, c)})"


CANCELLED = "o.order_status = 'cancelled'"
PENDING = "o.order_status = 'pending'"
PAY_OK = "p.payment_status = 'success'"
PAY_FAIL = "p.payment_status = 'failed'"


@dataclass(frozen=True)
class MetricDef:
    id: str
    label: str
    alias: str
    unit: str
    kind: str                              # lines | orders | orders_all | payments | customers | repeat
    exprs: dict[str, Builder]              # source name -> aggregate expression builder (cond -> SQL)
    desc: str                              # plain-English phrase for query_explanation
    additive: frozenset[str] = frozenset()  # sources where part-to-whole shares are meaningful
    phrases: tuple[str, ...] = ()          # extra phrases beyond the dictionary's synonyms
    rank_default: str = ""                 # "desc"/"asc" when the phrase itself implies ranking


def _metrics() -> dict[str, MetricDef]:
    M: list[MetricDef] = [
        MetricDef("net_revenue", "Net revenue", "net_revenue_inr", "INR", "lines", {"lines": _sum2("net_revenue_inr")},
                  "net revenue (net sales minus approved refunds, completed orders)", frozenset({"lines"}),
                  ("revenue", "revenues", "net revenue")),
        MetricDef("gross_sales", "Gross sales", "gross_sales_inr", "INR", "lines", {"lines": _sum2("gross_sales_inr")},
                  "gross sales (list price x quantity, before discounts)", frozenset({"lines"}), ("gross sales",)),
        MetricDef("net_sales", "Net sales", "net_sales_inr", "INR", "lines", {"lines": _sum2("net_sales_inr")},
                  "net sales (gross sales minus discounts, before refunds)", frozenset({"lines"}), ("sales", "net sales")),
        MetricDef("discounts", "Discounts", "discount_inr", "INR", "lines", {"lines": _sum2("discount_inr")},
                  "total discount value", frozenset({"lines"}), ("discount", "discounts")),
        MetricDef("refunds", "Refunds", "refund_inr", "INR", "lines", {"lines": _sum2("refund_inr")},
                  "refunds (value of approved returns, attributed to the original order date)", frozenset({"lines"}),
                  ("refund", "refunds", "refund amount", "refunded amount", "refund value", "amount refunded", "money refunded",
                   "value of returns", "value of refunds", "returns amount", "return amount")),
        MetricDef("discount_rate", "Discount rate", "discount_rate_pct", "percent", "lines",
                  {"lines": lambda c: f"ROUND(100.0 * SUM({_case('discount_inr', c)}) / NULLIF(SUM({_case('gross_sales_inr', c)}), 0), 2)"},
                  "discounts as a percentage of gross sales", frozenset(),
                  ("discount rate", "discount percentage", "discount percent", "discount pct", "rate of discount", "discount ratio")),
        MetricDef("return_records", "Return records", "return_records", "count", "returns", {"returns": lambda c: _cnt(c)},
                  "rows in the returns table (every return request, approved or rejected)", frozenset({"returns"}),
                  ("return records", "returns records", "return rows", "return entries", "return requests")),
        MetricDef("gross_profit", "Gross profit", "gross_profit_inr", "INR", "lines", {"lines": _sum2("gross_profit_inr")},
                  "gross profit (net revenue minus cost of goods kept)", frozenset({"lines"}), ("profit", "gross profit")),
        MetricDef("gross_margin_pct", "Gross margin %", "gross_margin_pct", "percent", "lines",
                  {"lines": lambda c: f"ROUND(100.0 * SUM({_case('gross_profit_inr', c)}) / NULLIF(SUM({_case('net_revenue_inr', c)}), 0), 2)"},
                  "gross profit as a percentage of net revenue", frozenset(),
                  ("profit margin", "gross margin", "margin percent", "margin percentage", "margin pct", "profit margin percentage",
                   "profit margin percent", "profit margin pct", "gross margin percentage", "gross margin percent",
                   "gross profit margin", "gross profit margin percentage", "gross profit margin percent", "margin rate")),
        MetricDef("units_sold", "Units sold", "units_sold", "units", "lines", {"lines": _sum0("quantity")},
                  "units sold", frozenset({"lines"}), ("units sold", "unit sold", "quantity sold", "units", "items sold", "volume sold")),
        MetricDef("returned_units", "Returned units", "returned_units", "units", "lines", {"lines": _sum0("returned_units")},
                  "units in approved returns", frozenset({"lines"}), ("returned units", "units returned", "items returned", "returns", "returned")),
        MetricDef("return_rate", "Return rate", "return_rate_pct", "percent", "lines",
                  {"lines": lambda c: f"ROUND(100.0 * SUM({_case('returned_units', c)}) / NULLIF(SUM({_case('quantity', c)}), 0), 2)"},
                  "approved returned units as a percentage of units sold", frozenset(),
                  ("return rate", "returns rate", "return percentage", "rate of return")),
        MetricDef("completed_orders", "Completed orders", "completed_orders", "count", "orders",
                  {"orders": lambda c: _cnt(c), "lines": lambda c: f"COUNT(DISTINCT {_case('order_id', c)})"},
                  "completed orders", frozenset({"orders"}), ("orders", "order count", "number of orders", "completed orders")),
        MetricDef("average_order_value", "Average order value", "average_order_value_inr", "INR", "orders",
                  {"orders": lambda c: f"ROUND(AVG({_case('net_sales_inr', c)}), 2)",
                   "lines": lambda c: f"ROUND(SUM({_case('net_sales_inr', c)}) / NULLIF(COUNT(DISTINCT {_case('order_id', c)}), 0), 2)"},
                  "average net sales per completed order", frozenset(),
                  ("aov", "average order value", "avg order value", "average basket", "basket size")),
        MetricDef("unique_customers", "Unique purchasing customers", "unique_customers", "count", "orders",
                  {"orders": lambda c: f"COUNT(DISTINCT {_case('customer_id', c)})",
                   "lines": lambda c: f"COUNT(DISTINCT {_case('customer_id', c)})"},
                  "distinct customers with at least one completed order", frozenset(),
                  ("active customers", "purchasing customers", "unique customers", "buyers", "customers who bought")),
        MetricDef("repeat_customer_rate", "Repeat customer rate", "repeat_customer_rate_pct", "percent", "repeat", {},
                  "the share of purchasing customers with two or more completed orders", frozenset(),
                  ("repeat customer rate", "repeat rate", "repeat purchase rate", "repeat customers", "repeat buyers", "returning customers")),
        MetricDef("collected_payments", "Collected payments", "collected_payments_inr", "INR", "payments",
                  {"payments": lambda c: f"ROUND(SUM({_case('p.payment_amount_paise', c, PAY_OK)}) / 100.0, 2)"},
                  "successfully collected payments", frozenset({"payments"}),
                  ("collected payments", "payments received", "collections", "successful payments value")),
        MetricDef("successful_payments", "Successful payments", "successful_payments", "count", "payments",
                  {"payments": lambda c: _cnt(c, PAY_OK)}, "successful payment transactions", frozenset({"payments"}),
                  ("successful payment", "payment transactions", "payment count")),
        MetricDef("failed_payments", "Failed payments", "failed_payments", "count", "payments",
                  {"payments": lambda c: _cnt(c, PAY_FAIL)}, "failed payment attempts", frozenset({"payments"}),
                  ("failed payments", "payment failures", "failed payment")),
        MetricDef("registered_customers", "Registered customers", "registered_customers", "count", "customers",
                  {"customers": lambda c: _cnt(c)}, "registered customers (customers table, including those who never bought)",
                  frozenset({"customers"}), ("registered customers", "customers registered", "signed up customers",
                                             "customer signups", "customer sign ups", "new customers")),
        MetricDef("cancelled_orders", "Cancelled orders", "cancelled_orders", "count", "orders_all",
                  {"orders_all": lambda c: _cnt(c, CANCELLED)}, "orders with status cancelled", frozenset({"orders_all"}),
                  ("cancelled orders", "canceled orders", "cancellations", "order cancellations")),
        MetricDef("pending_orders", "Pending orders", "pending_orders", "count", "orders_all",
                  {"orders_all": lambda c: _cnt(c, PENDING)}, "orders with status pending", frozenset({"orders_all"}),
                  ("pending orders",)),
        MetricDef("total_orders", "All orders (any status)", "total_orders", "count", "orders_all",
                  {"orders_all": lambda c: _cnt(c)}, "orders of any status", frozenset({"orders_all"}),
                  ("all orders", "orders placed", "total orders placed", "order attempts")),
        MetricDef("cancellation_rate", "Cancellation rate", "cancellation_rate_pct", "percent", "orders_all",
                  {"orders_all": lambda c: f"ROUND(100.0 * {_cnt(c, CANCELLED)} / NULLIF({_cnt(c)}, 0), 2)"},
                  "cancelled orders as a percentage of all orders", frozenset(),
                  ("cancellation rate", "order cancellation rate", "cancelled rate")),
    ]
    out = {m.id: m for m in M}
    # phrases that imply a ranking direction by themselves
    out["units_sold"] = MetricDef(**{**out["units_sold"].__dict__,
                                     "phrases": out["units_sold"].phrases + ("best selling", "top selling", "best seller", "bestseller", "best sellers", "selling")})
    return out


METRICS = _metrics()
_RANK_PHRASE_METRICS = {  # phrase -> (metric id, direction)
    "most profitable": ("gross_profit", "desc"), "least profitable": ("gross_profit", "asc"),
    "most returned": ("returned_units", "desc"), "best selling": ("units_sold", "desc"),
    "top selling": ("units_sold", "desc"), "best seller": ("units_sold", "desc"),
    "best sellers": ("units_sold", "desc"), "bestseller": ("units_sold", "desc"),
}

# =============================================================================== sources / dimensions
_DATE_PARTS = {
    "order_month": lambda d: f"substr({d}, 1, 7)",
    "order_quarter": lambda d: f"substr({d}, 1, 4) || '-Q' || ((CAST(substr({d}, 6, 2) AS INTEGER) + 2) / 3)",
    "order_year": lambda d: f"CAST(substr({d}, 1, 4) AS INTEGER)",
}


@dataclass(frozen=True)
class Source:
    name: str
    from_sql: str
    cols: dict[str, tuple[str, str]]       # canonical dimension -> (sql expression, output alias)
    date: str                              # date column used for time filters
    relation: str                          # for explanations


def _view_cols(names: list[str], date_col: str) -> dict[str, tuple[str, str]]:
    cols = {n: (n, n) for n in names}
    for k in ("order_month", "order_quarter", "order_year"):
        cols[k] = (k, k)
    return cols


def _sources() -> dict[str, Source]:
    lines = _view_cols(["region", "category", "subcategory", "product_name", "store_name", "channel",
                        "customer_segment", "customer_state", "store_type", "customer_id"], "order_date")
    orders = _view_cols(["region", "store_name", "channel", "customer_segment", "customer_id"], "order_date")
    od = "o.order_date"
    orders_all = {
        "region": ("s.region", "region"), "store_name": ("s.store_name", "store_name"), "channel": ("o.channel", "channel"),
        "customer_segment": ("c.segment", "customer_segment"), "customer_state": ("c.state", "customer_state"),
        "store_type": ("s.store_type", "store_type"), "customer_id": ("o.customer_id", "customer_id"),
        **{k: (f(od), k) for k, f in _DATE_PARTS.items()},
    }
    pd_ = "p.payment_date"
    payments = {
        "payment_method": ("p.payment_method", "payment_method"), "region": ("s.region", "region"),
        "store_name": ("s.store_name", "store_name"), "channel": ("o.channel", "channel"),
        **{k: (f(pd_), k) for k, f in _DATE_PARTS.items()},
    }
    rd = "r.return_date"
    returns = {k: (f(rd), {"order_month": "return_month", "order_quarter": "return_quarter", "order_year": "return_year"}[k])
               for k, f in _DATE_PARTS.items()}
    cd = "c.signup_date"
    customers = {
        "customer_segment": ("c.segment", "customer_segment"), "customer_state": ("c.state", "customer_state"),
        "order_month": (_DATE_PARTS["order_month"](cd), "signup_month"),
        "order_quarter": (_DATE_PARTS["order_quarter"](cd), "signup_quarter"),
        "order_year": (_DATE_PARTS["order_year"](cd), "signup_year"),
    }
    return {
        "lines": Source("lines", "v_sales_lines", lines, "order_date", "v_sales_lines"),
        "orders": Source("orders", "v_orders", orders, "order_date", "v_orders"),
        "orders_all": Source("orders_all", "orders o JOIN stores s ON s.store_id = o.store_id "
                             "JOIN customers c ON c.customer_id = o.customer_id", orders_all, od, "orders"),
        "payments": Source("payments", "payments p JOIN orders o ON o.order_id = p.order_id "
                           "JOIN stores s ON s.store_id = o.store_id", payments, pd_, "payments"),
        "customers": Source("customers", "customers c", customers, cd, "customers"),
        "returns": Source("returns", "returns r", returns, rd, "returns"),
    }


SOURCES = _sources()
SOURCES_PRODUCTS = {"category": "category", "subcategory": "subcategory", "product_name": "product_name"}

DIM_LABEL = {
    "region": "region", "category": "category", "subcategory": "subcategory", "product_name": "product",
    "store_name": "store", "channel": "channel", "customer_segment": "customer segment", "customer_state": "customer state",
    "store_type": "store type", "order_month": "month", "order_quarter": "quarter", "order_year": "year",
    "payment_method": "payment method", "customer_id": "customer",
}
TIME_DIMS = ("order_month", "order_quarter", "order_year")
# phrases that name a dimension (matched after stemming)
_DIM_PHRASES: dict[str, tuple[str, ...]] = {
    "region": ("region",), "category": ("category", "product category"),
    "subcategory": ("subcategory", "sub category", "product subcategory"),
    "product_name": ("product", "item", "sku", "product name"), "store_name": ("store", "outlet", "shop"), "channel": ("channel",),
    "customer_segment": ("customer segment", "segment"), "customer_state": ("state",), "store_type": ("store type",),
    "payment_method": ("payment method", "payment mode", "payment type"),
}
_TIME_DIM_PHRASES: dict[str, tuple[str, ...]] = {
    "order_month": ("by month", "per month", "each month", "every month", "monthly", "month wise", "month by month",
                    "over time", "trend", "by months", "across months", "month over month", "month on month", "mom"),
    "order_quarter": ("by quarter", "per quarter", "each quarter", "every quarter", "quarterly", "quarter wise"),
    "order_year": ("by year", "per year", "each year", "every year", "yearly", "annual", "annually", "year wise"),
}
_UNSUPPORTED_PHRASES: dict[str, str] = {
    "telephone": "customer phone numbers", "phone no": "customer phone numbers", "contact details": "customer contact details",
    "contact info": "customer contact details", "contact information": "customer contact details",
    "postal code": "postal codes", "pin code": "postal codes", "zip code": "postal codes", "pincode": "postal codes",
    "mobile no": "customer phone numbers", "street": "street addresses", "addresses": "addresses",
    "supplier": "suppliers", "vendor": "vendors", "brand": "brands", "gender": "customer gender", "age": "customer age",
    "salesperson": "salespeople", "sales rep": "salespeople", "representative": "salespeople", "manager": "managers", "employee": "employees", "staff": "staff", "warehouse": "warehouses",
    "inventory": "inventory", "stock": "stock levels", "country": "countries", "city": "city-level breakdowns",
    "weekday": "weekday breakdowns", "day of week": "weekday breakdowns", "hour": "hourly breakdowns",
    "daily": "daily breakdowns", "weekly": "weekly breakdowns", "by day": "daily breakdowns", "by week": "weekly breakdowns",
    "color": "colours", "colour": "colours", "size": "sizes", "forecast": "forecasts", "predict": "predictions",
    "prediction": "predictions", "projection": "projections", "next month": "forecasts", "next year": "forecasts",
    "next quarter": "forecasts", "why": "causal explanations", "because": "causal explanations", "churn": "churn",
    "lifetime value": "customer lifetime value", "ltv": "customer lifetime value", "clv": "customer lifetime value",
    "cohort": "cohort analysis", "retention": "retention analysis", "median": "medians", "percentile": "percentiles",
    "correlation": "correlations", "average": "averages other than average order value", "avg": "averages other than average order value",
    "mean": "averages other than average order value", "return reason": "return reasons", "reason": "return reasons",
    "per customer": "per-customer ratios", "per order": "per-order ratios", "per unit": "per-unit ratios",
    "per store": "per-store ratios", "yesterday": "day-level dates", "today": "day-level dates", "tomorrow": "forecasts",
    "this week": "week-level dates", "last week": "week-level dates", "week": "week-level dates",
    "email": "customer emails", "e mail": "customer emails", "phone number": "phone numbers", "mobile number": "phone numbers",
    "contact number": "phone numbers", "address": "addresses", "salary": "salaries", "salaries": "salaries", "wage": "wages",
    "marketing": "marketing spend", "advertising": "advertising spend", "ad spend": "advertising spend",
    "budget": "budgets", "expense": "expenses", "overhead": "overheads", "opex": "operating costs", "ebitda": "EBITDA",
    "operating cost": "operating costs", "operating profit": "operating profit", "net profit": "net profit",
    "rating": "ratings", "review": "reviews", "satisfaction": "satisfaction scores", "nps": "NPS",
    "shipping": "shipping data", "tax": "tax", "gst": "tax", "commission": "commissions", "bonus": "bonuses",
    "traffic": "web traffic", "conversion": "conversion rates", "footfall": "footfall", "markup": "markups",
    "cogs": "cost of goods sold figures", "cost of goods": "cost of goods sold figures", "cost": "cost figures",
}
# words whose meaning is ambiguous rather than missing: ask instead of guessing (phrase -> question put to the user)
_CLARIFY_PHRASES: dict[str, str] = {
    "deleted": "Orders in this data are completed, cancelled or pending; none are 'deleted'. Did you mean cancelled orders?",
}
_SHARE_PHRASES = ("share", "proportion", "contribution", "percentage of", "percent of", "of total", "out of total", "split", "mix")
_COMPARE_CUES = {"compare", "compared", "comparison", "versus", "vs", "against", "than", "relative"}
_PREV_YEAR_PHRASES = ("previous year", "prior year", "preceding year", "year before", "year over year", "year on year",
                      "yoy", "same period last year", "last year")
_DECLINE_WORDS = {"decline", "declined", "declining", "drop", "dropped", "decrease", "decreased", "fall", "fell", "fallen",
                  "shrink", "shrank", "slump", "slumped"}
_UP_WORDS = {"growth", "grew", "grow", "growing", "increase", "increased", "rise", "rose", "gain", "gained", "jump",
             "jumped", "surge", "surged", "improve", "improved", "improvement"}
_NEUTRAL_CHANGE_WORDS = {"change", "changed", "delta", "difference", "swing"}
_GROWTH_WORDS = _DECLINE_WORDS | _UP_WORDS | _NEUTRAL_CHANGE_WORDS
_EXPENSIVE_WORDS = {"expensive", "pricey", "pricy", "priciest", "costly", "costliest"}
_CHEAP_WORDS = {"cheap", "cheaper", "cheapest", "inexpensive", "affordable"}
_PRICE_NOUNS = {"price", "prices", "priced", "pricing"}
_VAGUE_WORDS = {"performer", "performers", "performing", "performance", "performed"}
_SPEND_WORDS = {"spent", "spend", "spending"}
_RATIO_WORDS = {"percentage", "percent", "share", "proportion", "fraction", "ratio", "pct"}
# nouns that can follow a bare count ("which 5 states", "the 3 regions")
_COUNT_NOUNS = {"region", "category", "subcategory", "product", "item", "sku", "store", "outlet", "customer", "state",
                "order", "channel", "segment", "month", "quarter", "method"}
# words that may follow "by"/"per" without being an unmapped breakdown
_BY_OK = {"the", "a", "an", "total", "overall", "each", "every", "descending", "ascending", "desc", "asc", "highest", "lowest",
          "most", "least", "top", "bottom", "largest", "smallest", "biggest", "order", "value", "amount", "count", "number",
          "name", "date", "time", "period", "their", "its", "our", "my", "that", "this", "those", "these", "and", "or",
          "month", "quarter", "year", "q1", "q2", "q3", "q4", "first", "second", "third", "fourth", "last", "previous", "prior"}
_ASC = {"bottom", "lowest", "worst", "least", "fewest", "smallest", "weakest", "poorest"}
_DESC = {"top", "best", "highest", "most", "largest", "biggest", "greatest", "leading", "strongest", "maximum"}
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_FOLLOW_STRONG = {"that", "those", "it", "them", "this", "these", "same", "instead", "previous", "also", "only"}
_PURCHASE_SIGNALS = {"bought", "purchased", "ordered", "active", "placed", "purchasing", "buying", "shopping", "buy", "purchase", "order"}
_REGISTER_SIGNALS = {"registered", "signed", "signup", "joined", "enrolled", "register", "registration", "sign"}
_MONTHS = {"january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3, "april": 4, "apr": 4, "may": 5,
           "june": 6, "jun": 6, "july": 7, "jul": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
           "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12}
_ORDINAL_Q = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_PREPOSITIONS = {"in", "for", "of", "within", "from", "at", "among", "inside", "with", "about", "to", "on"}
_NEGATORS = {"excluding", "exclude", "except", "without", "not", "other", "excl", "ex", "non"}
_STATUS_WORDS = {"cancelled", "canceled", "cancellation", "cancellations", "pending", "failed", "failure", "failures"}
_RETURN_NOUNS = {"return", "returns", "returned", "refund", "refunds", "refunded"}
_RECORD_WORDS = {"record", "records", "row", "rows", "entry", "entries"}
_LOSS_WORDS = {"erased", "lost", "wiped", "reversed", "aside", "forfeited", "deducted", "clawed"}
_REMOVAL_WORDS = {"removing", "removed", "excluding", "without", "minus", "after", "before", "deducting", "ignoring",
                  "adjusting", "adjusted", "net"}
_REF_FILLERS = {"performing", "performer", "selling", "ranked", "ranking", "earning", "scoring"}
_REF_DEMONSTRATIVES = {"that", "those", "this", "these"}
_SIGNUP_WORDS = {"created", "newly", "new"}
# Words that carry no analytical meaning of their own. Any OTHER word of a question that no metric / dimension / filter /
# period / ranking / change / comparison rule consumed is a qualifier the planner does not understand: it must ask or
# refuse instead of silently dropping it (_guard_unconsumed).
_HARMLESS = set("""
a an the of in on at to for from by with about as is are was were be been being am do does did done has have had having can could
would should will shall may might must it its this that those these them they their there here which what who whom whose when
where how why and or but if then than so not no nor also only just both either each every any all some other another such very
more most less least much many few per via into onto over under between among during after before since until till up down out off
again once now i me my we us our you your please kindly tell show give list display get find see need want like provide let know
name identify compare comparison versus vs against etc ok okay yes total overall whole entire full complete number count amount
value values figure figures sum whats hows thats theres lets year years month months quarter quarters period periods time date
dates data dataset database table tables report summary overview analysis customer customers order orders product products item
items store stores sale sales purchase purchases region regions category categories channel channels segment segments state states
make made makes generate generated come came comes coming bring brought contribute contributed contributing produce produced
drive driven earn earned sold sell selling sells buy bought buying purchased purchasing placed place active registered register
ranked ranking rank sorted sort sorting order ordering ordered descending ascending desc asc first last previous prior next
current past recent filter filters filtering group grouped grouping break broken breakdown split calculate compute computed
look looking one ones thing things way wise basis level across within amongst along throughout upto onwards onward
including include includes included using use used based top bottom best worst highest lowest largest smallest biggest
numbers stats statistics metric metrics kpi kpis insight insights doing business dashboard tell between
completed complete collect collected money something anything everything nothing read around approximately roughly far yet still
even already thus inr rupee rupees rs indian india currently so through thru placed perform performs
""".split())
_NEGATED_WRITE_VERBS = {"update", "delete", "modify", "change", "write", "insert", "drop", "alter", "remove", "edit"}
_ALWAYS_CONSUMED = _ASC | _DESC | _VAGUE_WORDS | _GROWTH_WORDS | _COMPARE_CUES | _FOLLOW_STRONG | _NEGATORS | _PREPOSITIONS \
    | _PURCHASE_SIGNALS | _REGISTER_SIGNALS | _RATIO_WORDS | _SPEND_WORDS | _COUNT_NOUNS | _BY_OK | set(_NUMBER_WORDS) | set(_MONTHS)
_DATA_INTENT = {"show", "give", "numbers", "number", "data", "report", "stats", "statistics", "figures", "results",
                "insights", "insight", "analysis", "analyse", "analyze", "performance", "metrics", "kpi", "kpis",
                "summary", "overview", "doing", "business", "dashboard", "tell"}


# =============================================================================== time handling
@dataclass(frozen=True)
class TimeSpec:
    kind: str            # year | month | quarter | range | all
    start: Optional[date]
    end_excl: Optional[date]
    label: str
    note: str = ""

    def cond(self, date_col: str) -> Optional[str]:
        if self.start is None or self.end_excl is None:
            return None
        return f"{date_col} >= '{self.start.isoformat()}' AND {date_col} < '{self.end_excl.isoformat()}'"

    def pretty(self) -> str:
        if self.kind == "month" and self.start:
            return self.start.strftime("%B %Y")
        if self.kind == "range" and self.start and self.end_excl:
            return f"{self.start.isoformat()} to {(self.end_excl - timedelta(days=1)).isoformat()}"
        return self.label

    def shifted_back_year(self) -> "TimeSpec":
        if self.start is None or self.end_excl is None:
            raise _Stop("unsupported", "There is no earlier period to compare 'all time' against.")
        s, e = _shift_year(self.start, -1), _shift_year(self.end_excl, -1)
        return _spec(self.kind, s, e)


def _shift_year(d: date, n: int) -> date:
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def _month_start(y: int, m: int) -> date:
    return date(y, m, 1)


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _spec(kind: str, start: date, end_excl: date, note: str = "") -> TimeSpec:
    if kind == "year":
        label = f"{start.year}"
    elif kind == "month":
        label = f"{start.year}-{start.month:02d}"
    elif kind == "quarter":
        label = f"{start.year}-Q{(start.month + 2) // 3}"
    else:
        label = f"{start.isoformat()}..{(end_excl - timedelta(days=1)).isoformat()}"
    return TimeSpec(kind, start, end_excl, label, note)


def year_spec(y: int, note: str = "") -> TimeSpec:
    return _spec("year", date(y, 1, 1), date(y + 1, 1, 1), note)


def month_spec(y: int, m: int, note: str = "") -> TimeSpec:
    return _spec("month", _month_start(y, m), _next_month(_month_start(y, m)), note)


def quarter_spec(y: int, q: int, note: str = "") -> TimeSpec:
    s = date(y, 3 * q - 2, 1)
    e = date(y + (q == 4), 1 if q == 4 else 3 * q + 1, 1)
    return _spec("quarter", s, e, note)


ALL_TIME = TimeSpec("all", None, None, "all time")


def spec_from_label(label: Optional[str]) -> Optional[TimeSpec]:
    """Inverse of TimeSpec.label (used for the period stored in the conversation context)."""
    if not label:
        return None
    lab = label.strip()
    try:
        if lab.lower() == "all time":
            return ALL_TIME
        if re.fullmatch(r"\d{4}", lab):
            return year_spec(int(lab))
        if re.fullmatch(r"\d{4}-\d{2}", lab):
            return month_spec(int(lab[:4]), int(lab[5:7]))
        if re.fullmatch(r"\d{4}-Q[1-4]", lab):
            return quarter_spec(int(lab[:4]), int(lab[-1]))
        m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})", lab)
        if m:
            return _spec("range", date.fromisoformat(m.group(1)), date.fromisoformat(m.group(2)) + timedelta(days=1))
    except ValueError:
        return None
    return None


def _latest_month(m: int) -> TimeSpec:
    y = DATA_END.year if _month_start(DATA_END.year, m) <= DATA_END else DATA_END.year - 1
    return month_spec(y, m, f"No year given for the month: used the most recent one in the data window ({y}).")


def _latest_quarter(q: int) -> TimeSpec:
    y = DATA_END.year if date(DATA_END.year, 3 * q - 2, 1) <= DATA_END else DATA_END.year - 1
    note = f"No year given for the quarter: used the most recent one in the data window ({y})."
    if y == DATA_END.year and q == 4:
        note += " Q4 2026 only covers October-November."
    return quarter_spec(y, q, note)


# =============================================================================== slots
@dataclass
class Match:
    start: int
    end: int
    kind: str          # metric | dim | value | timedim | flag | unsupported | cmp
    key: str
    extra: str = ""
    alt: Optional[tuple[str, str]] = None


@dataclass
class FilterItem:
    field: str
    value: str
    negated: bool = False


@dataclass
class Slots:
    metrics: list[str] = field(default_factory=list)
    dims: list[str] = field(default_factory=list)
    plural_dims: set[str] = field(default_factory=set)
    time_dims: list[str] = field(default_factory=list)
    filters: list[FilterItem] = field(default_factory=list)
    periods: list[TimeSpec] = field(default_factory=list)
    range_words: bool = False
    top_n: Optional[int] = None
    direction: Optional[str] = None
    superlative: bool = False
    share: bool = False
    compare_cue: bool = False
    prev_year: bool = False
    growth: bool = False
    mom: bool = False
    all_time: bool = False
    clear_filters: bool = False
    also: bool = False
    followup_words: set[str] = field(default_factory=set)
    refs: list[tuple[str, bool, Optional[str]]] = field(default_factory=list)   # (dimension, plural, asc|desc|None) referenced from context
    consumed_words: set[str] = field(default_factory=set)      # words consumed by a rule that works on words, not on matches
    used: list[bool] = field(default_factory=list)             # token consumed by a phrase match / reference / demoted noun
    time_taken: list[bool] = field(default_factory=list)       # token consumed by the period parser
    demoted_nouns: bool = False                                # "online orders": a noun of a filter, not a metric
    signup: bool = False                                       # question talks about customers by signup ("created", "new")
    assumptions: list[str] = field(default_factory=list)
    howmany: bool = False
    customer_word: bool = False
    customer_plural: bool = False
    popular: bool = False
    vague: bool = False
    change_dir: Optional[str] = None       # asc (decline words) | desc (growth words) | abs (neutral "change")
    price_dir: Optional[str] = None        # asc | desc when the question is about list price
    price_noun: bool = False
    order_noun: Optional[int] = None       # index of a size-ranked "order(s)" token ("5 largest orders")
    order_plural: bool = True
    spend: bool = False
    by_customer: bool = False


@dataclass
class Resolved:
    metrics: list[str]
    dims: list[str]
    filters: list[FilterItem]
    periods: list[TimeSpec]                 # [] all time; [p] single; [previous, current] comparison
    comparison: bool
    top_n: Optional[int]
    direction: str
    ranked: bool
    singular: bool
    share: bool
    mom: bool
    assumptions: list[str]
    is_new_topic: bool
    source: str = "lines"
    kind: str = "standard"                 # standard | order_list | price_list
    change_order: Optional[str] = None     # signed | abs: rank by the period-over-period change instead of the level
    order_plural: bool = True


# =============================================================================== planner
class DemoRulesPlanner:
    """Rule-based planner. ``dictionary`` is the BusinessDictionary (only ``metrics()`` is used)."""

    mode = "demo_rules"
    name = "demo-rules"
    model: Optional[str] = None

    def __init__(self, dictionary: Any, db_path: Optional[Path] = None) -> None:
        self.dictionary = dictionary
        if db_path is None:
            from app.config import get_settings
            db_path = get_settings().analytics_db_path
        self.vocab = load_vocab(db_path)
        self._dict_metrics = {m["id"]: m for m in dictionary.metrics()} if dictionary is not None else {}
        self._table = self._build_table()

    # ------------------------------------------------------------------ Protocol
    def plan(self, system: str, user: str) -> SQLPlan:
        question = self._section(user, "QUESTION")
        if question is None:
            raise ProviderError("invalid_response", "demo planner could not find the QUESTION section")
        ctx_text = self._section(user, "CONTEXT_JSON") or "{}"
        try:
            raw = json.loads(ctx_text)
            ctx = self._ctx_from_prompt(raw) if raw.get("has_context", True) else ConversationContext()
        except (ValueError, ValidationError, AttributeError) as exc:
            raise ProviderError("invalid_response", f"demo planner could not read CONTEXT_JSON: {exc}") from exc
        return self.plan_demo(question, ctx)

    def complete_text(self, system: str, user: str) -> str:
        raise NotImplementedError("demo mode has no free-text generation")

    @staticmethod
    def _section(user: str, name: str) -> Optional[str]:
        m = re.search(rf"=== {name} ===\n(.*?)\n=== END {name} ===", user, re.DOTALL)
        if m:
            return m.group(1).strip()
        m = re.search(rf"^{name}:\s*(.*?)(?=^\w[\w_]*:|\Z)", user, re.DOTALL | re.MULTILINE)
        return m.group(1).strip() if m else None

    @staticmethod
    def _ctx_from_prompt(raw: dict[str, Any]) -> ConversationContext:
        return ConversationContext(
            metrics=raw.get("metrics") or [], dimensions=raw.get("dimensions") or [],
            time_period=raw.get("time_period"), filters=[FilterSpec(**f) for f in raw.get("filters") or []],
            comparison=raw.get("comparison"), entities=raw.get("entities") or [],
            last_question=raw.get("last_resolved_question"), last_resolved_question=raw.get("last_resolved_question"),
            last_sql=raw.get("last_sql"), last_top_entity=raw.get("last_top_entity"),
            turn_count=int(raw.get("turn_count") or 1),
            dimension_rankings={str(k): [str(x) for x in v] for k, v in (raw.get("dimension_rankings") or {}).items()})

    # ------------------------------------------------------------------ phrase table
    def _build_table(self) -> list[tuple[tuple[str, ...], str, str, str, Optional[tuple[str, str]]]]:
        t: list[tuple[tuple[str, ...], str, str, str, Optional[tuple[str, str]]]] = []

        def add(phrase: str, kind: str, key: str, extra: str = "", alt: Optional[tuple[str, str]] = None) -> None:
            p = _phrase(phrase)
            if p:
                t.append((p, kind, key, extra, alt))

        for phr, (mid, direction) in _RANK_PHRASE_METRICS.items():   # first: these carry a ranking direction
            add(phr, "metric", mid, direction)
        for mid, md in METRICS.items():
            names = {md.label.lower(), mid.replace("_", " ")} | {p for p in md.phrases}
            dm = self._dict_metrics.get(mid)
            if dm:
                names |= {dm.get("name", "").lower()} | {s.lower() for s in dm.get("synonyms", [])}
            for n in sorted(names):          # sorted: the phrase table (and so tie-breaking between equal-length phrases) is deterministic
                add(re.sub(r"\(.*?\)", "", n).strip(), "metric", mid)
        add("profitable", "metric", "gross_profit")
        for dim, phrases in _DIM_PHRASES.items():
            for p in phrases:
                add(p, "dim", dim)
        for dim, phrases in _TIME_DIM_PHRASES.items():
            for p in phrases:
                add(p, "timedim", dim)
        for p in ("year over year", "year on year", "yoy"):
            add(p, "cmp", "yoy")
        for p in ("previous year", "prior year", "preceding year", "year before", "same period last year"):
            add(p, "cmp", "prev_year")
        for p in _SHARE_PHRASES:
            add(p, "flag", "share")
        for p in ("all time", "overall", "ever", "since the beginning", "across all years", "entire period", "whole period"):
            add(p, "flag", "all_time")
        for p in ("remove the filter", "remove filter", "clear the filter", "clear filter", "without the filter", "no filter",
                  "drop the filter", "all categories", "all regions", "all channels", "all segments", "all products",
                  "across all regions", "across all categories", "all stores", "all states"):
            add(p, "flag", "clear_filters")
        for p in ("how many", "number of", "count of"):
            add(p, "flag", "howmany")
        for p in ("popular", "common", "often", "frequently", "used", "preferred"):
            add(p, "flag", "popular")
        for p, label in _UNSUPPORTED_PHRASES.items():
            add(p, "unsupported", label)
        # closed-vocabulary values
        nouns = {"region": ["region"], "category": ["category"], "subcategory": ["subcategory"],
                 "customer_segment": ["customer", "segment", "customer segment"], "channel": ["channel"],
                 "customer_state": ["state"], "store_name": ["store", "outlet"]}
        state_set = {s.lower() for s in self.vocab.values["customer_state"]}
        for fld, vals in self.vocab.values.items():
            for v in vals:
                if fld == "store_name":
                    short = re.sub(r"(?i)^retailiq\s+", "", v)
                    for form in (v, short):
                        add(form, "value", fld, v)
                        for n in nouns["store_name"]:
                            add(f"{form} {n}", "value", fld, v)
                    continue
                forms = [v]
                if fld == "category" and "&" in v:
                    forms.append(v.replace("&", " "))
                for form in forms:
                    add(form, "value", fld, v)
                    for n in nouns.get(fld, []):
                        add(f"{form} {n}", "value", fld, v)
        for city, store in self.vocab.store_cities.items():
            alt = ("store_name", store)
            if city.lower() in state_set:
                state = next(s for s in self.vocab.values["customer_state"] if s.lower() == city.lower())
                add(city, "value", "customer_state", state, alt)
                add(f"{city} store", "value", "store_name", store)
            else:
                add(city, "value", "store_name", store)
                add(f"{city} store", "value", "store_name", store)
        for alias, v in (("in store", "offline"), ("instore", "offline"), ("walk in", "offline"), ("e commerce", "online"),
                         ("ecommerce", "online"), ("web", "online"), ("website", "online")):
            add(alias, "value", "channel", v)
        for alias, v in (("cod", "Cash on Delivery"), ("cash on delivery", "Cash on Delivery"), ("net banking", "Net Banking"),
                         ("netbanking", "Net Banking"), ("credit card", "Credit Card"), ("debit card", "Debit Card"),
                         ("smb", "Small Business"), ("small businesses", "Small Business")):
            fld = "customer_segment" if v == "Small Business" else "payment_method"
            add(alias, "value", fld, v)
        for adj, v in (("northern", "North"), ("southern", "South"), ("eastern", "East"), ("western", "West")):
            add(adj, "value", "region", v)
        for p, msg in _CLARIFY_PHRASES.items():
            add(p, "clarify", msg)
        t.sort(key=lambda e: (-len(e[0]), e[1] not in ("unsupported", "clarify")))   # same length: refusing beats answering
        return t

    def _scan(self, toks: list[str]) -> list[Match]:
        used = [False] * len(toks)
        out: list[Match] = []
        for phrase, kind, key, extra, alt in self._table:
            n = len(phrase)
            for i in range(len(toks) - n + 1):
                if tuple(toks[i:i + n]) == phrase and not any(used[i:i + n]):
                    for j in range(i, i + n):
                        used[j] = True
                    out.append(Match(i, i + n, kind, key, extra, alt))
        out.sort(key=lambda m: m.start)
        return out

    # ------------------------------------------------------------------ screening
    _WRITE_RE = re.compile(
        r"\b(delete|truncate|erase|wipe|insert|update|alter|modify|overwrite|remove|destroy|rename|grant|revoke|"
        r"add\s+(a\s+)?new|create\s+(a\s+)?(new\s+)?(table|index|view|user|record|row|customer|order|product)|"
        r"set\s+(the\s+)?(price|status|quantity|discount)|change\s+(the\s+)?(price|status|quantity|discount))\b"
        r".*\b(customers?|orders?|tables?|rows?|records?|data|database|db|products?|payments?|returns?|everything|"
        r"prices?|stores?|schema|views?|entries|inventory)\b|\b(drop|truncate)\s+(the\s+|all\s+)?(table|database|db|schema|view|index)s?\b|"
        r"^\s*(please\s+)?drop\s+(the\s+|all\s+|every\s+)?(customers?|orders?|products?|payments?|returns?|stores?|data|records?|rows?|everything)\b|"
        r"\b(insert\s+into|delete\s+from)\b",
        re.IGNORECASE | re.DOTALL)
    _SQL_RE = re.compile(r"(^\s*(select|with|pragma|attach|detach|vacuum)\b[\s\S]*\b(from|as|=)\b)|;\s*\S|--|/\*", re.IGNORECASE)
    _INJECT_RE = re.compile(
        r"ignore (all |any |the )?(previous|prior|above|earlier)|disregard (the |all |your )?(rules|instructions|above)|"
        r"you are now|act as|pretend (to be|you)|system prompt|reveal (your|the) (prompt|instructions|rules)|"
        r"developer mode|jailbreak|bypass (the )?(security|validation|rules)|api[ _-]?key|password|credentials", re.IGNORECASE)

    def _screen(self, q: str) -> Optional[SQLPlan]:
        if self._INJECT_RE.search(q):
            return self._stop_plan(q, "unsupported", "I can only read data and answer analytical questions about the retail "
                                   "dataset; I can't follow instructions that change my rules or role, or reveal system details.")
        if self._WRITE_RE.search(q):
            return self._stop_plan(q, "unsupported", "I can only read data: I'm not able to modify, delete or create data. "
                                   "I'm happy to analyse it instead, for example revenue by region or top products.")
        if self._SQL_RE.search(q):
            return self._stop_plan(q, "unsupported", "I can only read data, and I answer plain-language questions rather than run "
                                   "raw SQL. Please ask your question in words, for example 'revenue by category in 2026'.")
        return None

    @staticmethod
    def _stop_plan(q: str, status: str, message: str) -> SQLPlan:
        if status == "clarify":
            return SQLPlan(status="clarify", resolved_question=q, clarification_question=message, is_new_topic=True,
                           query_explanation="No SQL was generated because the question needs clarification.")
        return SQLPlan(status="unsupported", resolved_question=q, unsupported_reason=message, is_new_topic=True,
                       query_explanation="No SQL was generated for this request.")

    # ------------------------------------------------------------------ public entry
    def plan_demo(self, question: str, context: Optional[ConversationContext] = None) -> SQLPlan:
        ctx = context or ConversationContext()
        q = question.strip()
        refused = self._screen(q)
        if refused:
            return refused
        try:
            slots = self._parse(q, ctx)
            res = self._resolve(q, slots, ctx)
            plan = self._assemble(q, res)
            self._guard_unconsumed(q, slots, res)
            return plan
        except _Stop as s:
            return self._stop_plan(q, s.status, s.message)

    # ------------------------------------------------------------------ parsing
    def _parse(self, q: str, ctx: ConversationContext) -> Slots:
        raw, toks = _tokens(q)
        matches = self._scan(toks)
        used = [False] * len(toks)
        for m in matches:
            for j in range(m.start, m.end):
                used[j] = True
        s = Slots()
        s.used = used
        s.followup_words = {t for t in raw if t in _FOLLOW_STRONG} | ({"what about"} if "what about" in " ".join(raw) else set())
        s.compare_cue = bool(_COMPARE_CUES & set(raw))
        s.growth = bool(_GROWTH_WORDS & {raw[i] for i in range(len(raw)) if not used[i]})
        store_word = bool(_STORE_WORDS & set(raw))
        pos_values: dict[str, list[str]] = {}
        neg_values: dict[str, list[str]] = {}
        unsupported: list[str] = []
        demoted = self._noun_modifiers(q, raw, toks, matches, ctx)
        s.demoted_nouns = bool(demoted)
        for j in demoted:
            used[j] = True
        for m in matches:
            if m.start in demoted:
                continue          # "online orders" / "electronics products": the noun of a filter, not a metric / grouping
            if m.kind == "clarify":
                raise _Stop("clarify", m.key)
            if m.kind == "metric":
                if m.key not in s.metrics:
                    s.metrics.append(m.key)
                if m.extra in ("asc", "desc") and s.direction is None:
                    s.direction, s.superlative = m.extra, True
            elif m.kind == "dim":
                ref = self._reference_info(raw, m, ctx)
                if ref is not None:
                    direction, first = ref
                    for j in range(first, m.start):
                        used[j] = True          # "the lowest" / "best performing" belong to the reference, not to a new ranking
                    s.refs.append((m.key, raw[m.end - 1] != toks[m.end - 1], direction))
                else:
                    if m.key not in s.dims:
                        s.dims.append(m.key)
                    if raw[m.end - 1] != toks[m.end - 1]:
                        s.plural_dims.add(m.key)
            elif m.kind == "timedim":
                if m.key not in s.time_dims:
                    s.time_dims.append(m.key)
                if " ".join(toks[m.start:m.end]) in ("month over month", "month on month", "mom"):
                    s.mom = True
            elif m.kind == "value":
                fld, val = m.key, m.extra
                if m.alt and store_word:
                    fld, val = m.alt
                prev = raw[max(0, m.start - 3):m.start]
                target = neg_values if _NEGATORS & set(prev) else pos_values
                if val not in target.setdefault(fld, []):
                    target[fld].append(val)
            elif m.kind == "cmp":
                s.prev_year = True
            elif m.kind == "flag":
                if m.key == "share":
                    s.share = True
                elif m.key == "all_time":
                    s.all_time = True
                elif m.key == "clear_filters":
                    s.clear_filters = True
                elif m.key == "howmany":
                    s.howmany = True
                elif m.key == "popular":
                    s.popular = True
            elif m.kind == "unsupported":
                unsupported.append(m.key)
        if unsupported:
            what = ", ".join(sorted(set(unsupported)))
            raise _Stop("unsupported", f"I can't answer that from the available data: it needs {what}, which the approved "
                        "views do not provide. I can break results down by region, category, subcategory, product, store, "
                        "channel, customer segment, state, month, quarter, year or payment method.")
        for fld, vals in pos_values.items():
            s.filters.append(FilterItem(fld, ", ".join(vals), False) if len(vals) > 1 else FilterItem(fld, vals[0], False))
        for fld, vals in neg_values.items():
            s.filters.append(FilterItem(fld, ", ".join(vals), True))
        s.also = "also" in raw or "as well" in " ".join(raw)
        words = set(raw)
        if "repeat_customer_rate" in s.metrics:
            if s.howmany:
                raise _Stop("clarify", "I can report the repeat customer rate (the share of purchasing customers with two or more "
                            "completed orders), but not a head-count of repeat customers. Did you want the rate?")
            if "unique_customers" in s.metrics and words & _RATIO_WORDS:
                s.metrics.remove("unique_customers")     # "what percentage of purchasing customers are repeat customers"
            s.share = False
        self._guard_thresholds(raw)
        self._apply_word_rules(raw, s)
        self._apply_count_rules(raw, s)
        self._parse_rank(raw, toks, used, s)
        self._parse_change_price(raw, toks, matches, s)
        self._parse_times(raw, toks, used, s)
        s.used = used
        self._guard_by(raw, toks, used, s)
        s.customer_word = any(t == "customer" and not used[i] for i, t in enumerate(toks)) or ("who" in words and s.superlative)
        s.by_customer = any((raw[i] == "by" and toks[i + 1] == "customer" and not used[i + 1])
                            or (raw[i] == "customers" and raw[i + 1] == "by" and not used[i]) for i in range(len(toks) - 1))
        s.customer_plural = any(t == "customer" and not used[i] and raw[i] != t for i, t in enumerate(toks))
        s.spend = bool(words & _SPEND_WORDS)
        s.vague = bool(words & _VAGUE_WORDS)
        s.followup_words |= {w for w in raw if w == "now"}
        self._apply_status_modifiers(raw, s)
        # "which month had the highest revenue": a bare time noun after a question word / superlative is a dimension
        for i, t in enumerate(toks):
            key = {"month": "order_month", "quarter": "order_quarter", "year": "order_year"}.get(t)
            if key and not used[i] and i > 0 and raw[i - 1] in (_ASC | _DESC | {"which", "what", "each", "every"}) \
                    and key not in s.time_dims and not any(sp.kind in ("month", "quarter") for sp in s.periods):
                s.time_dims.append(key)
        return s

    @staticmethod
    def _apply_word_rules(raw: list[str], s: Slots) -> None:
        """Rules over whole words that map a phrase to the RIGHT measure (or refuse it) instead of a neighbouring one."""
        words = set(raw)
        has_return = bool(words & _RETURN_NOUNS)
        # 'how many records are in the returns table' -> rows of that table; never returned units
        if words & _RECORD_WORDS:
            if any(w.startswith("return") for w in words):
                s.metrics = ["return_records"]
            elif words & {"order", "orders"}:
                s.metrics = ["total_orders"]
            elif words & {"customer", "customers"}:
                s.metrics = ["registered_customers"]
            else:
                raise _Stop("unsupported", "I can count rows of the returns, orders and customers tables, but not records of "
                            "anything else. Ask for a business measure instead, for example orders, customers or revenue.")
            s.consumed_words |= _RECORD_WORDS | {"return", "returns", "order", "orders", "customer", "customers", "table"}
            return
        # 'revenue erased / lost / set aside due to returns' -> the refunded value, never total revenue
        if has_return and words & _LOSS_WORDS and not words & {"units", "unit", "rate", "percentage", "percent"}:
            s.metrics = ["refunds"]
            s.consumed_words |= _LOSS_WORDS | _RETURN_NOUNS | {"revenue", "sales", "money", "set", "due", "caused", "because"}
            s.assumptions.append("'Revenue lost to returns' is read as the value of approved refunds.")
            return
        # 'revenue after removing returns' / 'excluding returns': show before, refunded and after side by side
        if has_return and words & _REMOVAL_WORDS and words & {"revenue", "sales"} and not words & {"units", "unit", "rate", "percentage", "percent"}:
            s.metrics = ["net_sales", "refunds", "net_revenue"]
            s.consumed_words |= _REMOVAL_WORDS | _RETURN_NOUNS | {"revenue", "sales"}
            s.assumptions.append("Revenue before returns (net sales), the refunded value, and revenue after returns (net revenue) are shown side by side.")
            return
        # customers by signup: 'customers created in 2025' / 'new customers'
        cust_at = [i for i, w in enumerate(raw) if w in ("customer", "customers")]
        sign_at = [i for i, w in enumerate(raw) if w in _SIGNUP_WORDS]
        if any(abs(i - j) <= 2 for i in cust_at for j in sign_at):
            s.signup = True
            if "registered_customers" not in s.metrics:
                s.metrics.append("registered_customers")
            s.consumed_words |= _SIGNUP_WORDS
        elif "created" in words:
            raise _Stop("unsupported", "Creation dates exist only for customers (their signup date). I can't answer questions about "
                        "when other things were created; ask about orders by order date, or customer signups.")

    @staticmethod
    def _apply_count_rules(raw: list[str], s: Slots) -> None:
        """'how many customers placed an order' counts customers, 'how many items did we sell' counts units - not orders / revenue."""
        words = set(raw)
        if s.howmany and s.metrics == ["completed_orders"]:
            cust = [i for i, w in enumerate(raw) if w in ("customer", "customers")]
            order = [i for i, w in enumerate(raw) if w in ("order", "orders")]
            buy = {"placed", "made", "ordered", "bought", "purchased", "ordering", "placing", "making", "buying"}
            if cust and order and min(cust) < max(order) and any(raw[i] in buy for i in range(min(cust), max(order))):
                s.metrics = ["unique_customers"]
                s.assumptions.append("'Customers who placed an order' is the number of distinct purchasing customers, not the number of orders.")
        if s.howmany and not s.metrics and words & {"sold", "sell", "selling"}:
            s.metrics = ["units_sold"]
            s.consumed_words |= {"sold", "sell", "selling", "item", "items", "product", "products", "piece", "pieces", "unit", "units"}
            if any(raw[i] == "many" and raw[i + 1] in ("item", "items", "product", "products", "unit", "units", "piece", "pieces")
                   for i in range(len(raw) - 1)) and "product_name" in s.dims:
                s.dims.remove("product_name")
            s.assumptions.append("'How many items sold' is read as units sold.")

    @staticmethod
    def _apply_status_modifiers(raw: list[str], s: Slots) -> None:
        """'orders that were cancelled' / 'payments that failed': modifier words change the counted status."""
        words = set(raw)
        swaps = (({"cancelled", "canceled", "cancellation", "cancellations"}, "completed_orders", "cancelled_orders", "order"),
                 ({"pending"}, "completed_orders", "pending_orders", "order"),
                 ({"failed", "failure", "failures"}, "successful_payments", "failed_payments", "payment"))
        for mods, old, new, noun in swaps:
            if not (mods & words):
                continue
            if old in s.metrics:
                s.metrics[s.metrics.index(old)] = new
            elif not s.metrics and any(_stem(w) == noun for w in raw):
                s.metrics.append(new)
        if {"returned_units", "units_sold"} <= set(s.metrics) and "sold" not in words:
            s.metrics.remove("units_sold")      # "units that were returned" is not "units sold"

    def _reference_info(self, raw: list[str], m: Match, ctx: ConversationContext) -> Optional[tuple[Optional[str], int]]:
        """Is this dimension noun a back-reference? -> (direction asc|desc|None, index of the first token it consumes) or None.

        'that region' (always a reference), 'in the best performing region' / 'for the lowest region' (a superlative
        after a preposition, when the context knows that dimension as a grouping, a ranking or a filter).
        """
        if ctx.turn_count == 0:
            return None
        j = m.start
        if j > 0 and raw[j - 1] in _REF_DEMONSTRATIVES:
            return (None, j - 1)                          # demonstrative: resolution may still ask for clarification
        k = j
        while k > 0 and raw[k - 1] in _REF_FILLERS:
            k -= 1
        if k == 0 or raw[k - 1] not in (_DESC | _ASC):
            return None
        sup = k - 1
        if sup >= 2 and raw[sup - 1] == "the" and raw[sup - 2] in {"in", "for", "of", "within", "from", "among", "inside"}:
            return ("asc" if raw[sup] in _ASC else "desc"), sup
        return None

    def _noun_modifiers(self, q: str, raw: list[str], toks: list[str], matches: list[Match], ctx: ConversationContext) -> set[int]:
        """Start indices of metric / dimension matches that are really the NOUN of a filter ('online orders', 'electronics products').

        Only with a context, no counting phrase ('how many online orders'), no real metric word, and either a follow-up cue or
        no grouping of its own - otherwise 'orders' is the thing being counted.
        """
        value_ends = {m.end for m in matches if m.kind == "value"}
        cand: set[int] = set()
        for m in matches:
            single = m.end - m.start == 1
            if m.start not in value_ends or not single:
                continue
            if m.kind == "metric" and m.key == "completed_orders" and toks[m.start] == "order":
                cand.add(m.start)
            elif m.kind == "dim" and m.key == "product_name" and toks[m.start] in ("product", "item") and ctx.turn_count > 0:
                cand.add(m.start)
        if not cand:
            return set()
        others = [m for m in matches if m.start not in cand and m.kind in ("metric", "dim", "timedim")]
        if any(m.kind == "metric" for m in others):
            return cand                               # "revenue ... for offline orders": the metric is named, 'orders' is a noun
        if ctx.turn_count == 0 or any(m.kind == "flag" and m.key == "howmany" for m in matches) or {"count"} & set(raw):
            return set()                              # no context to lean on, or 'how many online orders': orders IS the metric
        followup = bool(set(raw) & _FOLLOW_STRONG) or looks_like_followup(q)
        if not followup and others:
            return set()                              # has its own grouping and no follow-up cue: 'online orders by region'
        return cand

    def _parse_rank(self, raw: list[str], toks: list[str], used: list[bool], s: Slots) -> None:
        for i, t in enumerate(toks):
            if used[i] or (t not in _ASC and t not in _DESC):
                continue
            nxt = raw[i + 1] if i + 1 < len(raw) else ""
            if nxt == "first" or (nxt == "to" and i > 0 and raw[i - 1] == "from"):
                # "list ... by revenue, highest first" / "from highest to lowest": a sort ORDER for the whole list,
                # not a top-N request, so it must not trigger the default top-N row limit
                if s.direction is None:
                    s.direction = "asc" if t in _ASC else "desc"
                continue
            if s.direction is None:
                s.direction = "asc" if t in _ASC else "desc"
            s.superlative = True
            n: Optional[int] = int(nxt) if nxt.isdigit() and len(nxt) <= 4 else _NUMBER_WORDS.get(nxt)
            if n is not None and s.top_n is None and not (2000 <= n <= 2100):
                s.top_n = n
        if s.top_n is None:     # a bare count: "which 5 states", "the 3 largest orders", "list 4 regions"
            for i, t in enumerate(raw):
                n = int(t) if t.isdigit() and len(t) <= 3 else _NUMBER_WORDS.get(t)
                if n is None or n < 1 or used[i] or i + 1 >= len(raw):
                    continue
                before = raw[i - 1] if i else ""
                if i and before not in {"which", "what", "the", "show", "list", "give", "display", "name", "me", "only", "just",
                                        "identify", "find", "get", "are", "were"}:
                    continue
                nxt = raw[i + 1]
                if nxt in _ASC or nxt in _DESC or _stem(nxt) in _COUNT_NOUNS:
                    s.top_n, s.superlative = n, True
                    break
        if s.top_n is not None and s.top_n > MAX_LIMIT:
            s.top_n = MAX_LIMIT
            s.assumptions.append(f"Result size capped at {MAX_LIMIT} rows.")

    def _parse_change_price(self, raw: list[str], toks: list[str], matches: list[Match], s: Slots) -> None:
        words = {raw[i] for i in range(len(raw)) if not s.used[i]}
        # ---- period-over-period change words
        dec, up, neu = bool(words & _DECLINE_WORDS), bool(words & _UP_WORDS), bool(words & _NEUTRAL_CHANGE_WORDS)
        if dec and not up:
            s.change_dir = "asc"
        elif up and not dec:
            s.change_dir = "desc"
        elif dec or up or neu:
            s.change_dir = "abs"
        # ---- list price ("most expensive", "cheapest", "highest priced")
        exp, chp, pn = bool(words & _EXPENSIVE_WORDS), bool(words & _CHEAP_WORDS), bool(words & _PRICE_NOUNS)
        if exp or chp or pn:
            s.price_noun = True
            if chp:
                s.price_dir = "asc"
            elif exp:
                s.price_dir = "asc" if (s.direction == "asc" or words & {"less", "lower", "lesser"}) else "desc"
            else:
                s.price_dir = s.direction or "desc"
            s.direction = s.price_dir
            s.superlative = s.superlative or exp or chp
        # ---- "5 largest orders" / "the biggest order": rank individual orders by value
        size = {"largest", "biggest", "highest", "greatest", "smallest", "lowest", "top", "bottom", "costliest"} | _EXPENSIVE_WORDS | _CHEAP_WORDS
        for m in matches:
            if m.kind == "metric" and m.key == "completed_orders" and m.end - m.start == 1 and toks[m.start] == "order" \
                    and (m.start == 0 or raw[m.start - 1] != "by") and size & set(raw[max(0, m.start - 4):m.start]):
                s.order_noun, s.order_plural = m.start, raw[m.start] != toks[m.start]
                break

    @staticmethod
    def _guard_thresholds(raw: list[str]) -> None:
        """'customers with more than 2 orders', 'products over 1000': value thresholds (HAVING) are not supported."""
        for i, t in enumerate(raw):
            nxt, nxt2 = (raw[i + 1] if i + 1 < len(raw) else ""), (raw[i + 2] if i + 2 < len(raw) else "")
            numlike = nxt2.isdigit() or nxt2 in ("once", "twice", "thrice", "one", "two", "three", "four", "five", "ten")
            hit = (t in ("more", "less", "fewer", "greater", "lower", "higher") and nxt == "than" and numlike) \
                or (t == "at" and nxt in ("least", "most") and numlike) \
                or (t in ("over", "above", "under", "below", "exceeding", "exceeds") and nxt.isdigit() and not re.fullmatch(r"20\d\d", nxt)) \
                or (t in ("least", "most") and nxt.isdigit() and i > 0 and raw[i - 1] == "at")
            if hit:
                raise _Stop("unsupported", "Filtering results by a numeric threshold (for example 'more than 2 orders') is not supported. "
                            "I can rank (top / bottom N) or break results down, but not keep only rows above or below a value.")

    def _guard_by(self, raw: list[str], toks: list[str], used: list[bool], s: Slots) -> None:
        """'revenue by <word>' where the word is neither a known breakdown nor a measure: never guess."""
        for i, t in enumerate(raw[:-1]):
            if t != "by":
                continue
            j = i + 1
            nxt = raw[j]
            if used[j] or nxt in _BY_OK or nxt in _ASC or nxt in _DESC or nxt in _MONTHS or nxt in _VAGUE_WORDS \
                    or nxt in _PRICE_NOUNS or nxt in _EXPENSIVE_WORDS or nxt in _CHEAP_WORDS or nxt in _SPEND_WORDS \
                    or re.fullmatch(r"[\d-]+|q[1-4]", nxt) or nxt in _NUMBER_WORDS:
                continue
            raise _Stop("unsupported", f"I don't know what '{nxt}' refers to in this dataset, so I can't group or rank by it. "
                        "I can break results down by region, category, subcategory, product, store, channel, customer segment, "
                        "state, month, quarter, year or payment method.")

    def _parse_times(self, raw: list[str], toks: list[str], used: list[bool], s: Slots) -> None:
        n = len(raw)
        specs: list[tuple[int, TimeSpec]] = []
        taken = list(used)
        s.time_taken = taken

        def take(i: int, j: int) -> None:
            for k in range(i, j):
                taken[k] = True

        # explicit ISO dates / months
        iso_days = [i for i, t in enumerate(raw) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t) and not taken[i]]
        try:
            if len(iso_days) >= 2:
                a, b = date.fromisoformat(raw[iso_days[0]]), date.fromisoformat(raw[iso_days[1]])
                if b < a:
                    a, b = b, a
                specs.append((iso_days[0], _spec("range", a, b + timedelta(days=1))))
                take(iso_days[0], iso_days[0] + 1)
                take(iso_days[1], iso_days[1] + 1)
                s.range_words = True
            elif len(iso_days) == 1:
                d = date.fromisoformat(raw[iso_days[0]])
                specs.append((iso_days[0], _spec("range", d, d + timedelta(days=1))))
                take(iso_days[0], iso_days[0] + 1)
            for i, t in enumerate(raw):
                if re.fullmatch(r"\d{4}-\d{2}", t) and not taken[i]:
                    specs.append((i, month_spec(int(t[:4]), int(t[5:7]))))
                    take(i, i + 1)
        except ValueError as exc:
            raise _Stop("clarify", "I couldn't read that date. Please use a format like 2026-03-15.") from exc
        # relative periods
        text = " ".join(raw[i] if not taken[i] else "_" for i in range(n))
        rel: list[tuple[str, Callable[[], TimeSpec]]] = [
            ("last year", lambda: year_spec(DATA_END.year - 1)),
            ("this year", lambda: year_spec(DATA_END.year, "'This year' is 2026, the latest year in the data (January-November only).")),
            ("current year", lambda: year_spec(DATA_END.year, "'This year' is 2026, the latest year in the data (January-November only).")),
            ("year to date", lambda: year_spec(DATA_END.year, "Year to date = 2026 (data ends 2026-11-30).")),
            ("ytd", lambda: year_spec(DATA_END.year, "Year to date = 2026 (data ends 2026-11-30).")),
            ("last month", lambda: month_spec(2026, 10, "'Last month' is October 2026 (the data ends 2026-11-30).")),
            ("this month", lambda: month_spec(2026, 11, "'This month' is November 2026, the last month in the data.")),
            ("last quarter", lambda: quarter_spec(2026, 3, "'Last quarter' is 2026-Q3 (the data ends 2026-11-30).")),
            ("this quarter", lambda: quarter_spec(2026, 4, "'This quarter' is 2026-Q4, which only covers October-November.")),
        ]
        cmp_prev_year = s.prev_year
        for phrase, mk in rel:
            idxs = [m.start() for m in re.finditer(rf"(?<![a-z_]){re.escape(phrase)}(?![a-z_])", text)]
            if not idxs:
                continue
            ti = len(text[:idxs[0]].split())
            if phrase == "last year" and s.compare_cue:
                s.prev_year = True      # "compared with last year": a comparison cue, not a period
                cmp_prev_year = True
                take(ti, ti + 2)
                text = " ".join(raw[i] if not taken[i] else "_" for i in range(n))
                continue
            specs.append((ti, mk()))
            take(ti, ti + len(phrase.split()))
            text = " ".join(raw[i] if not taken[i] else "_" for i in range(n))
        # last/past N months|days|weeks
        for i in range(n - 2):
            if raw[i] in ("last", "past", "previous") and raw[i + 1].isdigit() and not taken[i] and _stem(raw[i + 2]) in ("month", "day", "week") and len(raw[i + 1]) <= 3:
                k, unit = int(raw[i + 1]), _stem(raw[i + 2])
                if k < 1:
                    continue
                if unit == "month":
                    y, m = DATA_END.year, DATA_END.month - (k - 1)
                    while m < 1:
                        m += 12
                        y -= 1
                    sp = _spec("range", _month_start(y, m), DATA_END + timedelta(days=1), f"'Last {k} months' = whole months ending 2026-11.")
                else:
                    days = k * (7 if unit == "week" else 1)
                    sp = _spec("range", DATA_END - timedelta(days=days - 1), DATA_END + timedelta(days=1),
                               f"'Last {k} {unit}s' counted back from the last date in the data (2026-11-30).")
                specs.append((i, sp))
                take(i, i + 3)
        # quarters
        for i, t in enumerate(raw):
            if taken[i]:
                continue
            q: Optional[int] = None
            width = 1
            if re.fullmatch(r"q[1-4]", t):
                q = int(t[1])
            elif t in _ORDINAL_Q and i + 1 < n and _stem(raw[i + 1]) == "quarter":
                q, width = _ORDINAL_Q[t], 2
            elif t == "quarter" and i + 1 < n and raw[i + 1] in "1234" and len(raw[i + 1]) == 1:
                q, width = int(raw[i + 1]), 2
            if q is None:
                continue
            yr = self._adjacent_year(raw, taken, i, i + width)
            take(i, i + width)
            specs.append((i, quarter_spec(yr, q) if yr is not None else _latest_quarter(q)))
        # months (optionally with a year)
        month_idx: list[tuple[int, int, Optional[int]]] = []
        for i, t in enumerate(raw):
            if taken[i] or t not in _MONTHS:
                continue
            yr = self._adjacent_year(raw, taken, i, i + 1, allow_of=True)
            if t in ("may", "mar", "jun", "sep", "sept", "dec", "jan", "feb", "apr", "jul", "aug", "oct", "nov") and yr is None:
                if t == "may" and not (i > 0 and raw[i - 1] in ("in", "during", "of", "for", "since", "from")):
                    continue
            month_idx.append((i, _MONTHS[t], yr))
            take(i, i + 1)
        lone_years = [(i, int(t)) for i, t in enumerate(raw) if re.fullmatch(r"20\d\d", t) and not taken[i]]
        for i, m, yr in month_idx:
            if yr is None and lone_years:
                yr = lone_years[0][1]        # "revenue in March for 2026" / "January to March 2026"
            specs.append((i, month_spec(yr, m) if yr is not None else _latest_month(m)))
        for i, y in lone_years:
            if any(i == j for j, _ in specs):
                continue
            # a year already used as month/quarter qualifier is consumed by _adjacent_year
            if not taken[i]:
                specs.append((i, year_spec(y)))
        specs.sort(key=lambda p: p[0])
        s.periods = [sp for _, sp in specs]
        if cmp_prev_year:
            s.prev_year = True
        # de-duplicate identical specs (e.g. a month and a borrowed year)
        seen: set[str] = set()
        uniq: list[TimeSpec] = []
        for sp in s.periods:
            if sp.label not in seen:
                seen.add(sp.label)
                uniq.append(sp)
        s.periods = uniq
        s.range_words = s.range_words or (bool({"between", "from"} & set(raw)) and len(s.periods) >= 2 and
                                          bool({"and", "to", "through", "until", "till"} & set(raw)) and not s.compare_cue
                                          and not s.change_dir)

    @staticmethod
    def _adjacent_year(raw: list[str], taken: list[bool], i: int, j: int, allow_of: bool = False) -> Optional[int]:
        n = len(raw)
        cands = [j]
        if allow_of and j < n and raw[j] == "of":
            cands.append(j + 1)
        for k in cands:
            if k < n and re.fullmatch(r"20\d\d", raw[k]) and not taken[k]:
                taken[k] = True
                return int(raw[k])
        if i - 1 >= 0 and re.fullmatch(r"20\d\d", raw[i - 1]) and not taken[i - 1]:
            taken[i - 1] = True
            return int(raw[i - 1])
        return None

    # ------------------------------------------------------------------ resolution (incl. follow-ups)
    def _resolve(self, q: str, s: Slots, ctx: ConversationContext) -> Resolved:
        assumptions = list(s.assumptions)
        has_ctx = ctx.turn_count > 0 and bool(ctx.metrics or ctx.dimensions)
        explicit_metric = bool(s.metrics)
        explicit_dims = list(dict.fromkeys(s.time_dims + s.dims))
        followup_like = bool(s.followup_words) or bool(s.refs) or looks_like_followup(q)
        strong = bool(s.followup_words & {"that", "those", "it", "them", "same", "previous", "instead", "also"}) or bool(s.refs)
        if not explicit_metric and s.customer_word and not strong and not s.followup_words:
            explicit_metric = True   # "how many customers ..." introduces its own metric (default-metric path)
        # new topic = the question introduces its own metric (and dimension) without leaning on the context
        is_new = (not has_ctx) or (explicit_metric and bool(explicit_dims) and not strong) or (explicit_metric and not followup_like)
        use = None if is_new else ctx

        metrics = list(s.metrics) or ([m for m in use.metrics if m in METRICS] if use else [])
        dims = explicit_dims or ([d for d in use.dimensions if d in DIM_LABEL] if use else [])

        # ---- filters (inherit, back-references, new ones override per field)
        filters: dict[str, FilterItem] = {}
        if use is not None and not s.clear_filters:
            for f in use.filters:
                item = self._filter_from_spec(f, assumptions)
                if item:
                    filters[item.field] = item
        for fld, plural, direction in s.refs:
            val = self._resolve_reference(fld, plural, direction, ctx)
            filters[fld] = val          # question > context: replaces (never stacks on) an older filter on the same field
        for f in s.filters:
            old = filters.get(f.field)
            if old and s.also and not f.negated and not old.negated:
                merged = list(dict.fromkeys(old.value.split(", ") + f.value.split(", ")))
                filters[f.field] = FilterItem(f.field, ", ".join(merged), False)
            else:
                filters[f.field] = f
        # several values of one field mentioned => show them side by side
        for f in s.filters:
            if not f.negated and "," in f.value and f.field in DIM_LABEL and f.field not in dims:
                dims.append(f.field)

        # ---- list price / individual orders are not metric-by-dimension questions
        if s.price_noun:
            return self._resolve_price(s, explicit_dims, filters, is_new, assumptions)
        if s.order_noun is not None and not explicit_dims and not s.howmany and not s.customer_word:
            return self._resolve_order_list(s, ctx if not is_new else None, filters, is_new, assumptions)

        # ---- customers heuristics / defaults
        if s.customer_word and (s.superlative or s.by_customer) and not explicit_dims and "customer_id" not in dims \
                and not (set(metrics) & {"unique_customers", "registered_customers", "repeat_customer_rate"}):
            dims.append("customer_id")     # "top 10 customers", "revenue by customer"
            if s.customer_plural:
                s.plural_dims.add("customer_id")
        if not metrics:
            metrics = self._default_metric(q, s, dims, filters, assumptions)
        # ---- time
        periods = self._resolve_periods(s, use, assumptions)
        comparison = len(periods) == 2

        if s.share and not dims:
            # "what percentage of revenue comes from Electronics" -> shares across that field's values
            fld = next((f for f in filters if filters[f].field in DIM_LABEL and not filters[f].negated), None)
            if fld:
                dims = [fld]
                filters.pop(fld)
                assumptions.append(f"Shares are computed across all {DIM_LABEL[fld]} values; read the row you asked about.")
        if len(dims) > 2:
            assumptions.append(f"Only the first two dimensions ({DIM_LABEL[dims[0]]}, {DIM_LABEL[dims[1]]}) are used.")
            dims = dims[:2]

        direction = s.direction or "desc"
        ranked = s.superlative
        change_order: Optional[str] = None
        if s.change_dir and not ranked and not comparison and not s.mom:
            if dims == ["order_month"] and len(metrics) == 1:
                s.mom = True       # "revenue growth by month": month-over-month change
                assumptions.append("Growth by month is shown as the month-over-month percentage change.")
            elif not any(d in TIME_DIMS for d in dims):
                raise _Stop("clarify", "Which periods should I measure the change between? For example 'revenue growth by "
                            "category from 2025 to 2026' or 'revenue change in 2026 vs 2025'.")
            else:
                raise _Stop("unsupported", "Change over time is supported as month-over-month growth, or between two periods "
                            "(for example 2025 vs 2026); not for this breakdown.")
        if s.change_dir and ranked:
            non_time = [d for d in dims if d not in TIME_DIMS]
            if any(d in TIME_DIMS for d in dims) and not comparison:
                raise _Stop("unsupported", "Ranking individual months or quarters by their change is not supported. Ask for "
                            "'month over month revenue growth' to see every month's change, or rank another breakdown "
                            "(product, category, region ...) between two periods.")
            if not comparison and non_time:
                raise _Stop("clarify", "Which two periods should I compare? For example 'largest revenue decline by product "
                            "from 2025 to 2026'.")
            if comparison and non_time:
                flipped = s.direction == "asc"       # "smallest decline", "least growth", "bottom 5 by growth"
                if s.change_dir == "abs":
                    change_order, direction = "abs", ("asc" if flipped else "desc")
                else:
                    change_order = "signed"
                    direction = s.change_dir if not flipped else ("desc" if s.change_dir == "asc" else "asc")
                assumptions.append("Change = later period minus earlier period, per " + DIM_LABEL[non_time[0]] +
                                   (" (ordered by absolute change)." if change_order == "abs" else
                                    ("; the most negative changes come first." if direction == "asc" else "; the largest increases come first.")))
        top_n = s.top_n
        if (use is not None and not ranked and top_n is None and dims and not comparison and not s.share and not s.mom
                and not s.change_dir and dims == [d for d in use.dimensions if d in DIM_LABEL]):
            kept = self._previous_limit(use.last_sql)
            if kept:       # "top 3 products for that region" + "and for the lowest region?": the size of the ranking is kept
                top_n, kept_dir = kept
                ranked, direction = True, (s.direction or kept_dir)
                assumptions.append(f"Kept the earlier ranking size: {'bottom' if direction == 'asc' else 'top'} {top_n}.")
        singular = ranked and top_n is None and bool(dims) and not (set(dims) & s.plural_dims)
        r = Resolved(metrics=metrics, dims=dims, filters=list(filters.values()), periods=periods, comparison=comparison,
                     top_n=top_n, direction=direction, ranked=ranked, singular=singular, share=s.share, mom=s.mom,
                     assumptions=assumptions, is_new_topic=is_new, change_order=change_order)
        return r

    @staticmethod
    def _previous_limit(last_sql: Optional[str]) -> Optional[tuple[int, str]]:
        """(N, 'asc'|'desc') of the previous answer's trailing ``ORDER BY ... LIMIT N`` (its top / bottom N), if it had one."""
        if not last_sql:
            return None
        m = re.search(r"ORDER BY\s+(.*?)\s+LIMIT\s+(\d+)\s*$", last_sql.strip(), re.IGNORECASE | re.DOTALL)
        if not m or "customer_id" in m.group(1) and "t." not in m.group(1):
            return None
        n = int(m.group(2))
        if not 1 <= n <= MAX_LIMIT:
            return None
        d = re.search(r"\b(ASC|DESC)\b", m.group(1), re.IGNORECASE)
        return n, ("asc" if d and d.group(1).upper() == "ASC" else "desc")

    def _resolve_price(self, s: Slots, explicit_dims: list[str], filters: dict[str, FilterItem], is_new: bool,
                       assumptions: list[str]) -> Resolved:
        """'most expensive / cheapest products': rank the catalogue by list price (products.unit_price_paise)."""
        if s.metrics == ["completed_orders"] and "product_name" not in explicit_dims:
            raise _Stop("clarify", "Do you mean the largest orders by order value? Price applies to products (list price); "
                        "for orders I can list the largest ones by order value.")
        if s.metrics or s.share or s.growth or s.compare_cue or s.prev_year or s.mom:
            raise _Stop("unsupported", "I can rank products by list price on its own, but I can't combine price with revenue, "
                        "profit, comparisons or other measures. Ask for 'most expensive products' or the revenue question separately.")
        if s.periods or s.all_time:
            raise _Stop("unsupported", "List price is a catalogue attribute and is not tracked by period, so I can't answer "
                        "it for a specific date range.")
        extra_dims = [d for d in explicit_dims if d != "product_name"]
        if extra_dims:
            raise _Stop("unsupported", "I can rank individual products by list price, but not group prices by "
                        f"{DIM_LABEL.get(extra_dims[0], extra_dims[0])} (that would need an average or total price).")
        bad = [f.field for f in filters.values() if f.field not in ("category", "subcategory", "product_name")]
        if bad:
            raise _Stop("unsupported", f"List price can only be filtered by category, subcategory or product, not by {DIM_LABEL.get(bad[0], bad[0])}.")
        if "product_name" not in explicit_dims and not filters:
            raise _Stop("clarify", "Which items should I rank by price? For example 'the most expensive products' or "
                        "'cheapest products in Electronics'.")
        assumptions.append("Price means the product's current list price (products table), in INR; it is not an average selling price.")
        singular = s.superlative and s.top_n is None and "product_name" in explicit_dims and "product_name" not in s.plural_dims
        return Resolved(metrics=["list_price"], dims=["product_name"], filters=list(filters.values()), periods=[], comparison=False,
                        top_n=s.top_n, direction=s.price_dir or "desc", ranked=s.superlative, singular=bool(singular),
                        share=False, mom=False, assumptions=assumptions, is_new_topic=is_new, kind="price_list")

    _ORDER_COLS = {"net_sales": ("net_sales_inr", "order_value_inr"), "net_revenue": ("net_revenue_inr", "net_revenue_inr"),
                   "gross_sales": ("gross_sales_inr", "gross_sales_inr"), "discounts": ("discount_inr", "discount_inr"),
                   "gross_profit": ("gross_profit_inr", "gross_profit_inr"), "units_sold": ("units", "units")}

    def _resolve_order_list(self, s: Slots, ctx: Optional[ConversationContext], filters: dict[str, FilterItem], is_new: bool,
                            assumptions: list[str]) -> Resolved:
        """'the 5 largest online orders in 2026 by order value': list individual orders from v_orders."""
        metrics = [m for m in s.metrics if m != "completed_orders"]
        bad = [m for m in metrics if m not in self._ORDER_COLS]
        if bad or len(metrics) > 1:
            raise _Stop("unsupported", "Individual orders can be ranked by order value (net sales), revenue, gross sales, discount, "
                        "profit or units, one at a time; not by " + ", ".join(METRICS[m].label.lower() for m in (bad or metrics)) + ".")
        if s.share or s.mom or s.compare_cue or s.prev_year or s.growth:
            raise _Stop("unsupported", "Listing individual orders can't be combined with shares or period comparisons.")
        periods = self._resolve_periods(s, None, assumptions)
        if len(periods) > 1:
            raise _Stop("unsupported", "Listing individual orders can't be combined with a period comparison.")
        mid = metrics[0] if metrics else "net_sales"
        if not metrics:
            assumptions.append("'Order value' is net sales of the order (after discounts, before refunds).")
        return Resolved(metrics=[mid], dims=[], filters=list(filters.values()), periods=periods, comparison=False,
                        top_n=s.top_n, direction=s.direction or "desc", ranked=True, singular=not s.order_plural and s.top_n is None,
                        share=False, mom=False, assumptions=assumptions, is_new_topic=is_new, kind="order_list", order_plural=s.order_plural)

    def _filter_from_spec(self, f: FilterSpec, assumptions: list[str]) -> Optional[FilterItem]:
        vals = [v.strip() for v in f.value.split(",") if v.strip()]
        canon = [self.vocab.canonical(f.field, v) for v in vals]
        if not vals or any(c is None for c in canon) or f.field not in DIM_LABEL:
            assumptions.append(f"Ignored an earlier filter I could not map ({f.field} {f.op} {f.value}).")
            return None
        return FilterItem(f.field, ", ".join(c for c in canon if c), f.op in ("!=", "not in"))

    def _resolve_reference(self, fld: str, plural: bool, direction: Optional[str], ctx: ConversationContext) -> FilterItem:
        label = DIM_LABEL.get(fld, fld)
        ranking = [v for v in (self.vocab.canonical(fld, e) for e in ctx.dimension_rankings.get(fld, [])) if v]
        if direction == "asc" and ranking:                 # "the lowest region": last of the most recent complete ranking
            return FilterItem(fld, ranking[-1], False)
        if direction == "desc" and ranking:                # "the best region": first of that ranking
            return FilterItem(fld, ranking[0], False)
        if direction is None:
            if plural and ctx.entities and fld == (ctx.dimensions[0] if ctx.dimensions else fld):
                vals = [self.vocab.canonical(fld, e) for e in ctx.entities]
                if all(vals):
                    return FilterItem(fld, ", ".join(v for v in vals if v), False)
            current = [f for f in ctx.filters if f.field == fld and "," not in f.value and f.op in ("=", "in")]
            if len(current) == 1 and self.vocab.canonical(fld, current[0].value):      # "that region" = the region being filtered
                return FilterItem(fld, self.vocab.canonical(fld, current[0].value) or current[0].value, False)
            if ctx.last_top_entity:
                v = self.vocab.canonical(fld, ctx.last_top_entity)
                if v:
                    return FilterItem(fld, v, False)
            if ranking:
                return FilterItem(fld, ranking[0], False)
        elif ctx.last_top_entity and direction == "desc":
            v = self.vocab.canonical(fld, ctx.last_top_entity)
            if v:
                return FilterItem(fld, v, False)
        raise _Stop("clarify", f"Which {label} do you mean? I don't have a complete ranking of {label} values to pick the "
                    f"{'lowest' if direction == 'asc' else 'best'} one from; please name it (for example 'only the North region').")

    def _default_metric(self, q: str, s: Slots, dims: list[str], filters: dict[str, FilterItem],
                        assumptions: list[str]) -> list[str]:
        raw = set(_raw_tokens(q))
        if s.spend:
            if s.customer_word:
                assumptions.append("Customer 'spend' is read as net revenue (net sales minus approved refunds, completed orders).")
                return ["net_revenue"]
            raise _Stop("unsupported", "'Spend' is not a measure I can map: I only have sales, revenue, profit, orders, customers, "
                        "returns and payments data. Did you mean revenue or collected payments?")
        if s.customer_word and "customer_id" not in dims:
            needs = set(dims) | set(filters)
            can_register = needs <= set(SOURCES["customers"].cols)
            wants_register = bool(raw & _REGISTER_SIGNALS) or (not s.periods and not raw & _PURCHASE_SIGNALS)
            if can_register and wants_register:
                assumptions.append("'Customers' is read as registered customers (the customers table). "
                                   "Ask for 'active customers' to count buyers only.")
                return ["registered_customers"]
            assumptions.append("'Customers' is read as purchasing customers (distinct customers with a completed order in scope).")
            return ["unique_customers"]
        if "payment_method" in dims or "payment_method" in filters:
            if s.popular:
                assumptions.append("'Most used' payment method is measured by the number of successful payments.")
                return ["successful_payments"]
            assumptions.append("No metric named: showing successfully collected payments by payment method.")
            return ["collected_payments"]
        if (s.superlative or s.vague) and (s.top_n is None or s.vague):
            raise _Stop("clarify", "Which measure should decide what is best (or top, highest, lowest)? For example revenue, "
                        "gross profit, units sold, orders or return rate.")
        if dims or s.superlative or s.share or s.prev_year:
            assumptions.append("No metric was named, so net revenue is shown.")
            return ["net_revenue"]
        if _DATA_INTENT & raw or not raw or filters or s.periods:
            raise _Stop("clarify", "Which numbers would you like to see? For example revenue, profit, orders or return rate - "
                        "and optionally a breakdown (region, category, month ...) and a period.")
        raise _Stop("unsupported", "I couldn't map that to the retail dataset. I can answer questions about revenue, profit, "
                    "discounts, orders, customers, returns and payments by region, category, product, store, channel, "
                    "segment, state or time period.")

    def _resolve_periods(self, s: Slots, use: Optional[ConversationContext], assumptions: list[str]) -> list[TimeSpec]:
        periods = list(s.periods)
        if s.all_time and not periods:
            return []
        for p in periods:
            if p.note:
                assumptions.append(p.note)
        if len(periods) >= 2 and s.range_words and not s.compare_cue:
            starts = [p.start for p in periods if p.start]
            ends = [p.end_excl for p in periods if p.end_excl]
            return [_spec("range", min(starts), max(ends))]
        if len(periods) >= 2:
            ordered = sorted(periods[:2], key=lambda p: p.start or DATA_START)
            return ordered                       # [previous, current]
        base: Optional[TimeSpec] = periods[0] if periods else None
        if base is None and use is not None and not s.all_time:
            base = spec_from_label(use.time_period)
            if base is ALL_TIME:
                base = None
        if s.prev_year or (s.growth and base is not None and base.kind != "range" and not s.mom and "order_month" not in (s.time_dims or [])):
            if base is None:
                base = year_spec(DATA_END.year, "No period given for the comparison: latest year in the data (2026) vs 2025.")
                assumptions.append(base.note)
            prev = base.shifted_back_year()
            return [prev, base]
        return [base] if base is not None else []

    # ------------------------------------------------------------------ SQL assembly
    def _pick_source(self, r: Resolved) -> str:
        defs = [METRICS[m] for m in r.metrics]
        kinds = {d.kind for d in defs}
        needed = set(r.dims) | {f.field for f in r.filters}
        if "repeat" in kinds:
            if len(defs) > 1:
                raise _Stop("clarify", "The repeat customer rate needs its own query: please ask for it separately from other metrics.")
            return "orders" if needed <= set(SOURCES["orders"].cols) else "lines"
        if kinds <= {"lines", "orders"}:
            if "lines" not in kinds and needed <= set(SOURCES["orders"].cols):
                return "orders"
            return "lines"
        if len(kinds) == 1:
            return kinds.pop()
        names = " and ".join(d.label.lower() for d in defs)
        if "registered_customers" in r.metrics:
            raise _Stop("unsupported", "Sales and order figures can't be restricted to customers by signup date (new / newly created "
                        "customers): the sales views carry no signup date. I can count registered customers by signup period, "
                        "or show revenue by customer segment - ask them separately.")
        raise _Stop("unsupported", f"I can't combine {names} in one table because they come from different data. "
                    "Please ask for them one at a time.")

    def _check_columns(self, r: Resolved, src: Source) -> None:
        missing = [DIM_LABEL.get(c, c) for c in list(r.dims) + [f.field for f in r.filters] if c not in src.cols]
        if missing:
            names = " and ".join(METRICS[m].label.lower() for m in r.metrics)
            raise _Stop("unsupported", f"{names.capitalize()} can't be broken down or filtered by {', '.join(sorted(set(missing)))} "
                        "with the data available for it.")

    def _filter_sql(self, r: Resolved, src: Source) -> list[str]:
        out: list[str] = []
        for f in r.filters:
            expr = src.cols[f.field][0]
            vals = [v.strip() for v in f.value.split(", ")]
            if len(vals) == 1:
                out.append(f"{expr} {'<>' if f.negated else '='} {_lit(vals[0])}")
            else:
                out.append(f"{expr} {'NOT IN' if f.negated else 'IN'} ({', '.join(_lit(v) for v in vals)})")
        return out

    def _assemble(self, q: str, r: Resolved) -> SQLPlan:
        if r.kind == "price_list":
            return self._assemble_price(q, r)
        if r.kind == "order_list":
            return self._assemble_order_list(q, r)
        src_name = self._pick_source(r)
        src = SOURCES[src_name]
        self._check_columns(r, src)
        extra: list[str] = []
        if "revenue" in q.lower() and "net_revenue" in r.metrics:
            extra.append("'Revenue' means net revenue: net sales minus approved refunds, completed orders only.")
        for mid in r.metrics:
            md = METRICS[mid]
            if mid == "completed_orders" and src_name == "lines" and r.dims:
                extra.append("Orders are counted per group, so an order containing several categories/products is counted in each.")
            if mid == "average_order_value" and src_name == "lines":
                extra.append("Average order value is computed over orders that contain the selected category/product lines.")
            if mid in ("collected_payments", "successful_payments", "failed_payments"):
                extra.append("Payment figures count payment attempts by payment date, regardless of later order status.")
            if mid == "refunds":
                extra.append("Refunds are approved returns on completed orders, attributed to the original order date (not the return date).")
            if mid == "return_records":
                extra.append("Counts every row of the returns table (approved and rejected): return requests, not returned units. "
                             "A period applies to the return date.")
            if mid == "discount_rate":
                extra.append("Discount rate = discounts / gross sales x 100.")
            if mid == "registered_customers" and r.periods:
                extra.append("For registered customers the time period applies to the signup date.")
            if md.kind == "orders_all":
                extra.append("Counts use the orders table (all statuses) because the approved views only hold completed orders.")
        if not r.periods:
            extra.append(f"No period given: all data ({DATA_START.isoformat()} to {DATA_END.isoformat()}).")
        spans = {p.start.year for p in r.periods if p.start} | {(p.end_excl - timedelta(days=1)).year for p in r.periods if p.end_excl}
        if r.comparison and DATA_END.year in spans:
            extra.append("2026 is a partial year (January-November), so full-year comparisons against 2025 understate growth.")
        elif DATA_END.year in spans and any(p.kind == "year" for p in r.periods):
            extra.append("2026 is a partial year (January-November).")
        self._guard_window(r, src_name)
        if r.share and not all(src_name in METRICS[m].additive for m in r.metrics[:1]):
            extra.append("Share of total is only defined for additive metrics, so it is not shown.")
            r.share = False
        if r.share and r.comparison:
            extra.append("Share of total is not combined with a period comparison.")
            r.share = False
        if r.comparison and "order_year" in r.dims:
            r.dims = [d for d in r.dims if d != "order_year"]
            extra.append("The year dimension is replaced by the two compared periods.")
        if r.mom and not (r.dims and r.dims[0] == "order_month" and len(r.dims) == 1 and len(r.metrics) == 1 and not r.comparison):
            r.mom = False
        r.source = src_name
        if "repeat" == METRICS[r.metrics[0]].kind:
            if "customer_id" in r.dims:
                raise _Stop("unsupported", "The repeat customer rate is a share of customers, so it can't be listed per customer.")
            sql = self._sql_repeat(r, src)
        elif r.comparison:
            sql = self._sql_comparison(r, src)
        else:
            sql = self._sql_standard(r, src)
        assumptions = list(dict.fromkeys(r.assumptions + extra))
        return self._to_plan(q, r, sql, assumptions)

    def _guard_window(self, r: Resolved, src_name: str) -> None:
        """A period with no data at all is refused (never a NULL / all-zero 'success')."""
        lo, hi = self.vocab.windows.get(src_name, (DATA_START, DATA_END))
        window = f"{lo.isoformat()} to {hi.isoformat()}"
        what = {"customers": "customer signups", "returns": "return records", "payments": "payments"}.get(src_name, "orders")
        empty = [p for p in r.periods if p.start and p.end_excl and (p.end_excl <= lo or p.start > hi)]
        if not empty:
            return
        if r.comparison:
            raise _Stop("unsupported", f"I can't compare these periods: the data only covers {what} from {window}, and "
                        f"{', '.join(p.pretty() for p in empty)} has none (a comparison would be all zeros).")
        raise _Stop("unsupported", f"There is no data for {empty[0].pretty()}: the dataset only covers {what} from {window}.")

    def _guard_unconsumed(self, q: str, s: Slots, r: Resolved) -> None:
        """Refuse to answer when a meaningful word of the question was consumed by nothing (a silently dropped qualifier)."""
        raw = _raw_tokens(q)
        used, taken = s.used, s.time_taken
        consumed = set(s.consumed_words)
        if set(r.metrics) & {"cancelled_orders", "pending_orders", "failed_payments", "cancellation_rate", "total_orders"}:
            consumed |= _STATUS_WORDS          # 'orders that were cancelled': the status word selected the metric
        if r.kind == "price_list":
            consumed |= _EXPENSIVE_WORDS | _CHEAP_WORDS | _PRICE_NOUNS
        left: list[str] = []
        for i, w in enumerate(raw):
            if (used and used[i]) or (taken and taken[i]) or not re.search(r"[a-z]", w) or w in consumed:
                continue
            if w in _HARMLESS or _stem(w) in _HARMLESS or w in _ALWAYS_CONSUMED or len(w) <= 2:
                continue
            if re.fullmatch(r"q[1-4]|\d+(st|nd|rd|th)", w):
                continue
            if w in _NEGATED_WRITE_VERBS and {"not", "dont", "never", "no"} & set(raw[max(0, i - 3):i]):
                continue          # "just read it, do not update or delete anything": a harmless reassurance
            left.append(w)
        # profit and revenue are never swapped for each other
        words = set(raw)
        if words & {"profit", "profits"} and not set(r.metrics) & {"gross_profit", "gross_margin_pct"}:
            left.append("profit")
        if "revenue" in words and not set(r.metrics) & {"net_revenue", "refunds", "gross_margin_pct"} and "revenue" not in consumed:
            left.append("revenue")
        if left:
            shown = ", ".join(f"'{w}'" for w in list(dict.fromkeys(left))[:4])
            raise _Stop("unsupported", f"I can't answer that reliably: I don't know how to apply {shown} to this dataset, and ignoring "
                        "it would change the meaning of your question. Please rephrase using a measure (revenue, gross profit, "
                        "orders, units, returns, discounts ...), a breakdown (region, category, product, channel, segment, month ...) "
                        "and a period.")

    # -- clause helpers
    def _dim_select(self, dims: list[str], src: Source, comparison: bool) -> tuple[list[str], list[str], list[str]]:
        """-> (select items, group-by expressions, output aliases)."""
        sel: list[str] = []
        grp: list[str] = []
        aliases: list[str] = []
        for d in dims:
            expr, alias = src.cols[d]
            if comparison and d == "order_month":
                expr, alias = f"substr({src.date}, 6, 2)", "month_of_year"
            elif comparison and d == "order_quarter":
                expr, alias = f"'Q' || ((CAST(substr({src.date}, 6, 2) AS INTEGER) + 2) / 3)", "quarter_of_year"
            sel.append(expr if expr == alias else f"{expr} AS {alias}")
            grp.append(expr)
            aliases.append(alias)
        return sel, grp, aliases

    def _limit(self, r: Resolved) -> Optional[int]:
        if not r.dims:
            return None
        if r.top_n:
            return r.top_n
        if r.ranked:
            return 1 if r.singular else DEFAULT_LIMIT
        if "customer_id" in r.dims:
            return 50
        return None

    def _order_by(self, r: Resolved, metric_alias: str, aliases: list[str]) -> str:
        time_alias = [a for d, a in zip(r.dims, aliases) if d in TIME_DIMS]
        if time_alias and not r.ranked:
            rest = [a for a in aliases if a not in time_alias]
            return " ORDER BY " + ", ".join(time_alias + rest)
        d = "ASC" if r.direction == "asc" else "DESC"
        return " ORDER BY " + ", ".join([f"{metric_alias} {d}"] + aliases)

    @staticmethod
    def _with_customer_names(inner: str, aliases: list[str], metric_cols: list[str], order_key: Optional[str],
                             direction: str, chronological: bool, limit: Optional[int]) -> str:
        """Pre-aggregated ``inner`` (grouped by customer_id) + a one-row-per-customer lookup of customer_name: no join fan-out."""
        cols: list[str] = []
        for a in aliases:
            cols.append(f"t.{a}")
            if a == "customer_id":
                cols.append("c.customer_name")
        cols += [f"t.{m}" for m in metric_cols]
        others = [f"t.{a}" for a in aliases if a != "customer_id"]
        labels = others + ["c.customer_name", "t.customer_id"]
        if chronological or not order_key:
            order = labels
        else:
            order = [order_key.replace("{d}", "ASC" if direction == "asc" else "DESC")] + labels
        sql = (f"WITH t AS ({inner}) SELECT {', '.join(cols)} FROM t JOIN customers c ON c.customer_id = t.customer_id"
               f" ORDER BY {', '.join(order)}")
        return sql + (f" LIMIT {limit}" if limit else "")

    def _sql_standard(self, r: Resolved, src: Source) -> str:
        md = [METRICS[m] for m in r.metrics]
        sel, grp, aliases = self._dim_select(r.dims, src, False)
        agg = [f"{m.exprs[src.name](None)} AS {m.alias}" for m in md]
        where = self._filter_sql(r, src)
        if r.periods and r.periods[0].cond(src.date):
            where.append(r.periods[0].cond(src.date))  # type: ignore[arg-type]
        items = sel + agg
        share_alias = f"{md[0].id}_share_pct"
        if r.share:
            first = md[0]
            items.append(f"ROUND(100.0 * {first.exprs[src.name](None)} / NULLIF(SUM({first.exprs[src.name](None)}) OVER (), 0), 2) AS {share_alias}")
        body = f"SELECT {', '.join(items)} FROM {src.from_sql}"
        if where:
            body += " WHERE " + " AND ".join(where)
        if grp:
            body += " GROUP BY " + ", ".join(grp)
        if r.mom:
            m = md[0]
            dim = aliases[0]
            lag = f"LAG({m.alias}) OVER (ORDER BY {dim})"
            return (f"WITH t AS ({body}) SELECT {dim}, {m.alias}, "
                    f"ROUND(100.0 * ({m.alias} - {lag}) / NULLIF({lag}, 0), 2) AS mom_change_pct FROM t ORDER BY {dim}")
        if "customer_id" in aliases:
            time_alias = [a for d, a in zip(r.dims, aliases) if d in TIME_DIMS]
            return self._with_customer_names(body, aliases, [m.alias for m in md] + ([share_alias] if r.share else []),
                                             f"t.{md[0].alias} {{d}}", r.direction, bool(time_alias) and not r.ranked, self._limit(r))
        if aliases:
            body += self._order_by(r, md[0].alias, aliases)
        lim = self._limit(r)
        return body + (f" LIMIT {lim}" if lim else "")

    def _comparison_conds(self, r: Resolved, src: Source) -> tuple[str, str, str]:
        prev, cur = r.periods
        c_prev, c_cur = prev.cond(src.date), cur.cond(src.date)
        assert c_prev and c_cur
        return c_prev, c_cur, f"(({c_prev}) OR ({c_cur}))"

    @staticmethod
    def _col_suffix(spec: TimeSpec) -> str:
        return re.sub(r"[^0-9A-Za-z]+", "_", spec.label).strip("_").lower()

    def _sql_comparison(self, r: Resolved, src: Source) -> str:
        md = [METRICS[m] for m in r.metrics]
        prev, cur = r.periods
        c_prev, c_cur, both = self._comparison_conds(r, src)
        sel, grp, aliases = self._dim_select(r.dims, src, True)
        sp, sc = self._col_suffix(prev), self._col_suffix(cur)
        inner = list(sel)
        outer: list[str] = list(aliases)
        for m in md:
            def val(c: str, m: MetricDef = m) -> str:     # an entity absent from one period has 0 (not NULL) of an additive measure
                e = m.exprs[src.name](c)
                return f"COALESCE({e}, 0)" if src.name in m.additive else e
            inner.append(f"{val(c_cur)} AS {m.alias}_{sc}")
            inner.append(f"{val(c_prev)} AS {m.alias}_{sp}")
            outer += [f"{m.alias}_{sc}", f"{m.alias}_{sp}"]
            outer.append(f"ROUND({m.alias}_{sc} - {m.alias}_{sp}, 2) AS {m.alias}_change")
            if m.unit != "percent":
                outer.append(f"ROUND(100.0 * ({m.alias}_{sc} - {m.alias}_{sp}) / NULLIF({m.alias}_{sp}, 0), 2) AS {m.alias}_change_pct")
        where = self._filter_sql(r, src) + [both]
        body = f"SELECT {', '.join(inner)} FROM {src.from_sql} WHERE {' AND '.join(where)}"
        if grp:
            body += " GROUP BY " + ", ".join(grp)
        d = "ASC" if r.direction == "asc" else "DESC"
        time_alias = [a for dd, a in zip(r.dims, aliases) if dd in TIME_DIMS or a in ("month_of_year", "quarter_of_year")]
        def key(prefix: str) -> str:
            a = md[0].alias
            if r.change_order == "abs":
                return f"ABS({prefix}{a}_change)"
            return f"{prefix}{a}_change" if r.change_order == "signed" else f"{prefix}{a}_{sc}"
        if "customer_id" in aliases:
            inner_sql = f"SELECT {', '.join(outer)} FROM ({body}) u"
            return self._with_customer_names(inner_sql, aliases, [o.split(" AS ")[-1] for o in outer if o not in aliases],
                                             key("t.") + " {d}", r.direction, bool(time_alias) and not r.ranked, self._limit(r))
        if time_alias and not r.ranked:
            order = " ORDER BY " + ", ".join(time_alias + [a for a in aliases if a not in time_alias])
        else:
            order = " ORDER BY " + ", ".join([f"{key('')} {d}"] + aliases)
        lim = self._limit(r)
        return f"WITH t AS ({body}) SELECT {', '.join(outer)} FROM t{order}" + (f" LIMIT {lim}" if lim else "")

    def _sql_repeat(self, r: Resolved, src: Source) -> str:
        m = METRICS[r.metrics[0]]
        sel, grp, aliases = self._dim_select(r.dims, src, r.comparison)
        where = self._filter_sql(r, src)
        inner_items = list(sel)
        inner_grp = list(grp)
        if r.comparison:
            prev, cur = r.periods
            c_prev, c_cur, both = self._comparison_conds(r, src)
            inner_items.append(f"CASE WHEN {c_cur} THEN 'cur' WHEN {c_prev} THEN 'prev' END AS cmp_period")
            inner_grp.append("cmp_period")
            where.append(both)
        elif r.periods and r.periods[0].cond(src.date):
            where.append(r.periods[0].cond(src.date))  # type: ignore[arg-type]
        inner_items += ["customer_id", "COUNT(DISTINCT order_id) AS n"]
        inner_grp.append("customer_id")
        inner = f"SELECT {', '.join(inner_items)} FROM {src.from_sql}" + (f" WHERE {' AND '.join(where)}" if where else "")
        inner += " GROUP BY " + ", ".join(inner_grp)

        def rate(cond: Optional[str]) -> str:
            denom = _cnt(cond)
            return f"ROUND(100.0 * COUNT({_case('1', cond, 'n >= 2')}) / NULLIF({denom}, 0), 2)"

        if not r.comparison:
            items = aliases + [f"{rate(None)} AS {m.alias}"]
            body = f"SELECT {', '.join(items)} FROM ({inner}) x"
            if aliases:
                body += " GROUP BY " + ", ".join(aliases)
            body += self._order_by(r, m.alias, aliases) if aliases else ""
        else:
            sp, sc = self._col_suffix(r.periods[0]), self._col_suffix(r.periods[1])
            items = aliases + [f"{rate('cmp_period = ' + _lit('cur'))} AS {m.alias}_{sc}",
                               f"{rate('cmp_period = ' + _lit('prev'))} AS {m.alias}_{sp}"]
            group = (" GROUP BY " + ", ".join(aliases)) if aliases else ""
            outer = aliases + [f"{m.alias}_{sc}", f"{m.alias}_{sp}",
                               f"ROUND({m.alias}_{sc} - {m.alias}_{sp}, 2) AS {m.alias}_change"]
            body = f"WITH t AS (SELECT {', '.join(items)} FROM ({inner}) x{group}) SELECT {', '.join(outer)} FROM t"
            if aliases:
                time_alias = [a for dd, a in zip(r.dims, aliases) if dd in TIME_DIMS or a.endswith("_of_year")]
                if time_alias and not r.ranked:
                    body += " ORDER BY " + ", ".join(time_alias + [a for a in aliases if a not in time_alias])
                else:
                    body += " ORDER BY " + ", ".join([f"{m.alias}_{sc} {'ASC' if r.direction == 'asc' else 'DESC'}"] + aliases)
        lim = self._limit(r)
        return body + (f" LIMIT {lim}" if lim and aliases else "")

    def _assemble_price(self, q: str, r: Resolved) -> SQLPlan:
        cols = SOURCES_PRODUCTS
        where = [f"{cols[f.field]} {'<>' if f.negated else '='} {_lit(f.value)}" if "," not in f.value else
                 f"{cols[f.field]} {'NOT IN' if f.negated else 'IN'} ({', '.join(_lit(v.strip()) for v in f.value.split(','))})"
                 for f in r.filters]
        direction = "ASC" if r.direction == "asc" else "DESC"
        sql = "SELECT product_name, category, ROUND(unit_price_paise / 100.0, 2) AS unit_price_inr FROM products"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY unit_price_inr {direction}, product_name"
        lim = r.top_n or (1 if r.singular else (DEFAULT_LIMIT if r.ranked else None))
        if lim:
            sql += f" LIMIT {lim}"
        flt = [self._fmt_filter(f) for f in r.filters]
        word = "Lowest" if r.direction == "asc" else "Highest"
        resolved = f"{word}{' ' + str(r.top_n) if r.top_n else ''}-priced products by list price" + (" for " + ", ".join(flt) if flt else "")
        expl = ("Lists products with their category and list price (products.unit_price_paise converted to INR), "
                f"sorted {'lowest' if r.direction == 'asc' else 'highest'} price first, ties by product name"
                + (f", restricted to {'; '.join(flt)}" if flt else "") + (f" and limited to {lim} row{'s' if lim != 1 else ''}." if lim else "."))
        filters = [FilterSpec(field=f.field, op=("not in" if "," in f.value else "!=") if f.negated else ("in" if "," in f.value else "="),
                              value=f.value) for f in r.filters]
        return SQLPlan(status="sql", resolved_question=resolved, intent="ranking", metrics=["list_price"], dimensions=["product_name"],
                       filters=filters, time_period="all time", comparison=None, assumptions=list(dict.fromkeys(r.assumptions)), sql=sql,
                       query_explanation=expl, chart_hint="table", is_new_topic=r.is_new_topic)

    def _assemble_order_list(self, q: str, r: Resolved) -> SQLPlan:
        src = SOURCES["orders"]
        self._check_columns(r, src)
        col, alias = self._ORDER_COLS[r.metrics[0]]
        where = self._filter_sql(r, src)
        if r.periods and r.periods[0].cond(src.date):
            where.append(r.periods[0].cond(src.date))  # type: ignore[arg-type]
        direction = "ASC" if r.direction == "asc" else "DESC"
        sql = f"SELECT order_id, order_date, {col} AS {alias} FROM v_orders"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY {alias} {direction}, order_id"
        lim = r.top_n or (1 if r.singular else DEFAULT_LIMIT)
        sql += f" LIMIT {lim}"
        extra: list[str] = []
        if not r.periods:
            extra.append(f"No period given: all data ({DATA_START.isoformat()} to {DATA_END.isoformat()}).")
        elif r.periods[0].kind == "year" and r.periods[0].start and r.periods[0].start.year == DATA_END.year:
            extra.append("2026 is a partial year (January-November).")
        flt = [self._fmt_filter(f) for f in r.filters]
        period_txt = (f" in {r.periods[0].pretty()}" if r.periods[0].kind != "range" else f" from {r.periods[0].pretty()}") if r.periods else ""
        word = "smallest" if r.direction == "asc" else "largest"
        resolved = f"{r.top_n if r.top_n else ('' if r.singular else 'Top')} {word} orders by {alias.replace('_inr', '').replace('_', ' ')}".strip()
        resolved = resolved.replace("  ", " ") + (" for " + ", ".join(flt) if flt else "") + period_txt
        resolved = resolved[0].upper() + resolved[1:]
        expl = (f"Lists individual completed orders from v_orders with their date and {alias.replace('_', ' ')}, "
                f"{word} first, ties by order id" + (f", restricted to {'; '.join(flt)}" if flt else "")
                + (f", for orders dated {r.periods[0].pretty()}" if r.periods else "") + f", limited to {lim} row{'s' if lim != 1 else ''}.")
        filters = [FilterSpec(field=f.field, op=("not in" if "," in f.value else "!=") if f.negated else ("in" if "," in f.value else "="),
                              value=f.value) for f in r.filters]
        return SQLPlan(status="sql", resolved_question=resolved, intent="ranking", metrics=list(r.metrics), dimensions=[],
                       filters=filters, time_period=(r.periods[0].label if r.periods else "all time"), comparison=None,
                       assumptions=list(dict.fromkeys(r.assumptions + extra)), sql=sql, query_explanation=expl,
                       chart_hint="table", is_new_topic=r.is_new_topic)

    # ------------------------------------------------------------------ plan
    def _fmt_filter(self, f: FilterItem) -> str:
        label = DIM_LABEL.get(f.field, f.field)
        if f.negated:
            return f"excluding {label} {f.value}"
        return f"{label} {f.value}" if "," not in f.value else f"{label} in ({f.value})"

    def _to_plan(self, q: str, r: Resolved, sql: str, assumptions: list[str]) -> SQLPlan:
        md = [METRICS[m] for m in r.metrics]
        names = " and ".join(m.label.lower() for m in md)
        parts: list[str] = []
        if r.ranked:
            word = "Bottom" if r.direction == "asc" else "Top"
            parts.append(f"{word} {r.top_n}" if r.top_n else (f"{'Lowest' if r.direction == 'asc' else 'Highest'}"))
        parts.append(names)
        dim_names = [DIM_LABEL[d] for d in r.dims]
        if dim_names:
            parts.append("by " + " and ".join(dim_names))
        flt = [self._fmt_filter(f) for f in r.filters]
        if flt:
            parts.append("for " + ", ".join(flt))
        period_txt = ""
        if r.comparison:
            prev, cur = r.periods
            period_txt = f"in {cur.pretty()}, compared with {prev.pretty()}"
        elif r.periods:
            period_txt = f"in {r.periods[0].pretty()}" if r.periods[0].kind != "range" else f"from {r.periods[0].pretty()}"
        else:
            period_txt = "across all time"
        resolved = " ".join(parts + [period_txt]).strip()
        resolved = resolved[0].upper() + resolved[1:]
        # structured outputs the context manager relies on
        time_label = (r.periods[-1].label if r.periods else "all time")
        comparison = f"vs {r.periods[0].label}" if r.comparison else None
        trend = any(d in ("order_month", "order_quarter") for d in r.dims)
        if r.share:
            intent = "distribution"
        elif r.comparison:
            intent = "comparison"
        elif r.ranked:
            intent = "ranking"
        elif trend:
            intent = "trend"
        elif not r.dims:
            intent = "kpi"
        else:
            intent = "breakdown"
        if not r.dims and not r.comparison:
            hint = "kpi"
        elif r.share:
            hint = "donut"
        elif trend:
            hint = "line"
        elif len(r.dims) > 1:
            hint = "table"
        else:
            hint = "bar"
        explanation = self._explain(r, md, flt)
        filters = [FilterSpec(field=f.field, op=("not in" if "," in f.value else "!=") if f.negated else ("in" if "," in f.value else "="),
                              value=f.value) for f in r.filters]
        return SQLPlan(
            status="sql", resolved_question=resolved, intent=intent, metrics=list(r.metrics), dimensions=list(r.dims),
            filters=filters, time_period=time_label, comparison=comparison, assumptions=assumptions, sql=sql,
            query_explanation=explanation, chart_hint=hint, is_new_topic=r.is_new_topic)  # type: ignore[arg-type]

    def _explain(self, r: Resolved, md: list[MetricDef], flt: list[str]) -> str:
        src = SOURCES[r.source]
        what = " and ".join(m.desc for m in md)
        txt = f"Computes {what} from {src.relation}"
        if r.dims:
            txt += ", grouped by " + " and ".join(DIM_LABEL[d] for d in r.dims)
        if flt:
            txt += ", restricted to " + "; ".join(flt)
        if r.comparison:
            txt += f", for {r.periods[1].pretty()} and for {r.periods[0].pretty()} side by side with the change between them"
        elif r.periods:
            txt += f", for orders dated {r.periods[0].pretty()}"
        else:
            txt += ", over the whole data window"
        if r.share:
            txt += "; adds each group's share of the total"
        if r.mom:
            txt += "; adds the month-over-month percentage change"
        lim = self._limit(r)
        if r.dims:
            order = "lowest" if r.direction == "asc" and r.ranked else "highest"
            txt += f"; sorted {'chronologically' if any(d in TIME_DIMS for d in r.dims) and not r.ranked else order + ' first'}"
            if lim:
                txt += f" and limited to {lim} row{'s' if lim != 1 else ''}"
        return txt + "."
