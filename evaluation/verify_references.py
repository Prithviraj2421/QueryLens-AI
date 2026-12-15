"""Build and cross-check the benchmark's expected results.

Two independent methods per reference query:
  1. METHOD A - the reference SQL in reference_queries.sql, executed read-only against data/retail.db
     (mostly through the approved views v_sales_lines / v_orders).
  2. METHOD B - pure Python over the RAW base tables (no views, no pandas) in integer paise, using plain
     loops and dict joins.
Both must agree (exact for integers, 0.01 INR for money). Any mismatch FAILS loudly (exit code 1) and
nothing is written. With --write the verified expected blocks (columns + rows from method A) are written
into benchmark_questions.json. Expected values are never typed by hand.

Usage:  python evaluation/verify_references.py [--write] [--db data/retail.db]
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sqlite3
import sys
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Callable

EVAL_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVAL_DIR.parent
sys.path.insert(0, str(REPO_ROOT))
from evaluation.compare import compare_results  # noqa: E402

Result = tuple[list[str], list[list[Any]]]

# Minimum mandatory distribution of the benchmark (evaluated question turns).
REQUIRED_MIN = {"basic_aggregation": 6, "filtering_sorting": 4, "joins_grouping": 6, "time_series": 4,
                "business_metric": 6, "context_followup": 4}


# --------------------------------------------------------------------------- method A
def parse_reference_sql(path: Path) -> dict[str, str]:
    """Read '-- @id: <id>' blocks; comment lines are dropped; each query ends at ';'."""
    refs: dict[str, list[str]] = {}
    current: str | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("-- @id:"):
            current = stripped.split(":", 1)[1].split()[0]
            if current in refs:
                raise ValueError(f"duplicate reference id {current}")
            refs[current] = []
        elif current is not None and stripped and not stripped.startswith("--"):
            refs[current].append(line)
    out = {k: "\n".join(v).strip() for k, v in refs.items()}
    for k, sql in out.items():
        if not sql.endswith(";") or sql.count(";") != 1:
            raise ValueError(f"reference {k} must be exactly one statement ending in ';'")
    return out


def open_readonly(db_path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.execute("PRAGMA query_only = ON")
    return con


def run_sql(con: sqlite3.Connection, sql: str) -> Result:
    cur = con.execute(sql)
    cols = [d[0] for d in cur.description]
    return cols, [list(r) for r in cur.fetchall()]


# --------------------------------------------------------------------------- method B
def inr(paise: int) -> float:
    """Integer paise -> INR rounded to 2 decimals (exact decimal arithmetic, half-up)."""
    return float((Decimal(paise) / Decimal(100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def pct(num: int, den: int) -> float | None:
    """100 * num / den rounded half-up to 2 decimals; None for a zero denominator."""
    if den == 0:
        return None
    return float((Decimal(100) * Decimal(num) / Decimal(den)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Raw:
    """Raw base tables loaded with plain SELECT * and joined with dicts. Money stays in integer paise."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self.customers = {r[0]: {"name": r[1], "segment": r[2], "state": r[4]}
                          for r in con.execute("SELECT customer_id, customer_name, segment, city, state FROM customers")}
        self.stores = {r[0]: {"region": r[1]} for r in con.execute("SELECT store_id, region FROM stores")}
        self.products = {r[0]: {"name": r[1], "category": r[2], "price": r[3]}
                         for r in con.execute("SELECT product_id, product_name, category, unit_price_paise FROM products")}
        self.orders = {r[0]: {"customer": r[1], "store": r[2], "date": r[3], "channel": r[4], "status": r[5]}
                       for r in con.execute("SELECT order_id, customer_id, store_id, order_date, channel, order_status FROM orders")}
        self.payments = [{"order": r[0], "amount": r[1], "status": r[2]}
                         for r in con.execute("SELECT order_id, payment_amount_paise, payment_status FROM payments")]
        # approved returns summed per order item
        ret_units: dict[int, int] = defaultdict(int)
        ret_paise: dict[int, int] = defaultdict(int)
        for item_id, qty, refund, status in con.execute(
                "SELECT order_item_id, returned_quantity, refund_amount_paise, return_status FROM returns"):
            if status == "approved":
                ret_units[item_id] += qty
                ret_paise[item_id] += refund
        self.n_customers = len(self.customers)
        # one dict per order line of a COMPLETED order
        self.lines: list[dict[str, Any]] = []
        for item_id, order_id, product_id, qty, price, cost, disc in con.execute(
                "SELECT order_item_id, order_id, product_id, quantity, unit_price_paise, unit_cost_paise, "
                "discount_amount_paise FROM order_items"):
            o = self.orders[order_id]
            if o["status"] != "completed":
                continue
            net_sales = qty * price - disc
            net_rev = net_sales - ret_paise[item_id]
            cogs = cost * (qty - ret_units[item_id])
            cust, prod = self.customers[o["customer"]], self.products[product_id]
            self.lines.append({
                "order_id": order_id, "date": o["date"], "year": int(o["date"][:4]), "month": o["date"][:7],
                "quarter": f"{o['date'][:4]}-Q{(int(o['date'][5:7]) + 2) // 3}", "channel": o["channel"],
                "customer_id": o["customer"], "customer_name": cust["name"], "segment": cust["segment"],
                "state": cust["state"], "region": self.stores[o["store"]]["region"],
                "product_id": product_id, "product": prod["name"], "category": prod["category"],
                "qty": qty, "discount": disc, "net_sales": net_sales, "net_rev": net_rev,
                "ret_units": ret_units[item_id], "profit": net_rev - cogs,
            })
        # per completed order aggregate (net sales) for order-level questions
        self.order_net_sales: dict[int, int] = defaultdict(int)
        for ln in self.lines:
            self.order_net_sales[ln["order_id"]] += ln["net_sales"]

    def sum_by(self, keyfn: Callable[[dict], Any], valfn: Callable[[dict], int],
               where: Callable[[dict], bool] = lambda ln: True) -> dict[Any, int]:
        acc: dict[Any, int] = defaultdict(int)
        for ln in self.lines:
            if where(ln):
                acc[keyfn(ln)] += valfn(ln)
        return acc

    def completed_orders(self) -> list[dict[str, Any]]:
        """One record per completed order (order-level view rebuilt from raw tables)."""
        return [{"order_id": oid, **self.orders[oid], "year": int(self.orders[oid]["date"][:4]),
                 "region": self.stores[self.orders[oid]["store"]]["region"], "net_sales": ns}
                for oid, ns in self.order_net_sales.items()]


def ranked(d: dict[Any, int], reverse: bool = True) -> list[tuple[Any, int]]:
    """Sort by value (desc by default) with the key as ascending tie-break, like the reference SQL."""
    return sorted(d.items(), key=lambda kv: (-kv[1] if reverse else kv[1], kv[0]))


def _kv(cols: list[str], d: dict[Any, int], conv: Callable[[int], Any] = inr) -> Result:
    return cols, [[k, conv(v)] for k, v in d.items()]


def build_independent(raw: Raw) -> dict[str, Callable[[], Result]]:
    L = raw.lines
    orders = raw.completed_orders()
    rev = lambda ln: ln["net_rev"]  # noqa: E731

    def by_region_year(year: int | None = None, cat: str | None = None) -> dict[str, int]:
        return raw.sum_by(lambda ln: ln["region"], rev,
                          lambda ln: (year is None or ln["year"] == year) and (cat is None or ln["category"] == cat))

    def best_region() -> str:
        return ranked(by_region_year())[0][0]

    def products_in_best_region() -> dict[str, int]:
        br = best_region()
        return raw.sum_by(lambda ln: ln["product"], rev, lambda ln: ln["region"] == br)

    def orders_by(key: str, year: int | None) -> dict[str, int]:
        acc: dict[str, int] = defaultdict(int)
        for o in orders:
            if year is None or o["year"] == year:
                acc[o[key]] += 1
        return acc

    def return_rates() -> dict[str, tuple[int, int]]:
        units: dict[str, int] = defaultdict(int)
        ret: dict[str, int] = defaultdict(int)
        for ln in L:
            units[ln["category"]] += ln["qty"]
            ret[ln["category"]] += ln["ret_units"]
        return {c: (ret[c], units[c]) for c in units}

    def q08() -> Result:
        per = raw.sum_by(lambda ln: ln["customer_id"], rev)
        top = sorted(per.items(), key=lambda kv: (-kv[1], kv[0]))[:10]
        return ["customer_name", "net_revenue_inr"], [[raw.customers[c]["name"], inr(v)] for c, v in top]

    def q10() -> Result:
        cand = [o for o in orders if o["channel"] == "online" and o["year"] == 2026]
        cand.sort(key=lambda o: (-o["net_sales"], o["order_id"]))
        return ["order_id", "order_date", "order_value_inr"], [[o["order_id"], o["date"], inr(o["net_sales"])] for o in cand[:10]]

    def q15() -> Result:
        rates = {c: (r * 100.0 / u) for c, (r, u) in return_rates().items()}
        top = sorted(rates.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
        r, u = return_rates()[top]
        return ["category", "return_rate_pct"], [[top, pct(r, u)]]

    def q22() -> Result:
        n_orders: dict[int, int] = defaultdict(int)
        for o in orders:
            n_orders[o["customer"]] += 1
        repeat = sum(1 for n in n_orders.values() if n >= 2)
        return ["repeat_customer_rate_pct"], [[pct(repeat, len(n_orders))]]

    def q25() -> Result:
        r25 = raw.sum_by(lambda ln: ln["product"], rev, lambda ln: ln["year"] == 2025)
        r26 = raw.sum_by(lambda ln: ln["product"], rev, lambda ln: ln["year"] == 2026)
        dec = {p: r25.get(p, 0) - r26.get(p, 0) for p in set(r25) | set(r26)}
        pos = {p: d for p, d in dec.items() if r25.get(p, 0) > r26.get(p, 0)}
        return ["product_name", "revenue_decline_inr"], [[p, inr(d)] for p, d in ranked(pos)[:5]]

    def q28() -> Result:
        by = by_region_year()
        total = sum(by.values())
        return ["region", "revenue_share_pct"], [[r, pct(v, total)] for r, v in by.items()]

    def q19() -> Result:
        acc = raw.sum_by(lambda ln: (ln["month"], ln["channel"]), rev, lambda ln: ln["year"] == 2026)
        return ["order_month", "channel", "net_revenue_inr"], [[m, c, inr(v)] for (m, c), v in acc.items()]

    def q12() -> Result:
        r = raw.sum_by(lambda ln: ln["category"], rev)
        p = raw.sum_by(lambda ln: ln["category"], lambda ln: ln["profit"])
        return ["category", "net_revenue_inr", "gross_profit_inr"], [[c, inr(r[c]), inr(p[c])] for c in r]

    def s1_t3() -> Result:
        a = raw.sum_by(lambda ln: ln["region"], rev, lambda ln: ln["category"] == "Electronics" and ln["year"] == 2026)
        b = raw.sum_by(lambda ln: ln["region"], rev, lambda ln: ln["category"] == "Electronics" and ln["year"] == 2025)
        return ["region", "revenue_2026_inr", "revenue_2025_inr"], [[r, inr(a.get(r, 0)), inr(b.get(r, 0))] for r in sorted(set(a) | set(b))]

    def top1(d: dict[Any, int], cols: list[str], conv: Callable[[int], Any] = inr) -> Result:
        k, v = ranked(d)[0]
        return cols, [[k, conv(v)]]

    return {
        "R_Q01": lambda: (["registered_customers"], [[raw.n_customers]]),
        "R_Q02": lambda: (["net_revenue_inr"], [[inr(sum(ln["net_rev"] for ln in L))]]),
        "R_Q03": lambda: (["cancelled_orders"], [[sum(1 for o in raw.orders.values() if o["status"] == "cancelled")]]),
        "R_Q04": lambda: (["completed_orders"], [[len(orders)]]),
        "R_Q05": lambda: (["gross_profit_inr"], [[inr(sum(ln["profit"] for ln in L))]]),
        "R_Q06": lambda: (["total_discount_inr"], [[inr(sum(ln["discount"] for ln in L))]]),
        "R_Q07": lambda: (["product_name", "category", "unit_price_inr"],
                          [[p["name"], p["category"], inr(p["price"])]
                           for p in sorted(raw.products.values(), key=lambda p: (-p["price"], p["name"]))[:5]]),
        "R_Q08": q08,
        "R_Q09": lambda: (["product_name", "net_revenue_inr"],
                          [[p, inr(v)] for p, v in ranked(raw.sum_by(lambda ln: ln["product"], rev, lambda ln: ln["category"] == "Electronics"))]),
        "R_Q10": q10,
        "R_Q11": lambda: top1(by_region_year(), ["region", "net_revenue_inr"]),
        "R_Q12": q12,
        "R_Q13": lambda: top1(raw.sum_by(lambda ln: ln["segment"], lambda ln: ln["profit"]), ["customer_segment", "gross_profit_inr"]),
        "R_Q14": lambda: _kv(["channel", "net_revenue_inr"], raw.sum_by(lambda ln: ln["channel"], rev)),
        "R_Q15": q15,
        "R_Q16": lambda: (["customer_state", "net_revenue_inr"], [[s, inr(v)] for s, v in ranked(raw.sum_by(lambda ln: ln["state"], rev))[:5]]),
        "R_Q17": lambda: (["order_month", "net_revenue_inr"],
                          [[m, inr(v)] for m, v in sorted(raw.sum_by(lambda ln: ln["month"], rev, lambda ln: ln["year"] == 2026).items())]),
        "R_Q18": lambda: (["order_quarter", "completed_orders"], [[k, v] for k, v in sorted(_orders_per_quarter(orders).items())]),
        "R_Q19": q19,
        "R_Q20": lambda: top1(raw.sum_by(lambda ln: ln["month"], rev), ["order_month", "net_revenue_inr"]),
        "R_Q21": lambda: (["average_order_value_inr"], [[float((Decimal(sum(raw.order_net_sales.values())) / Decimal(len(orders)) / Decimal(100))
                                                                .quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))]]),
        "R_Q22": q22,
        "R_Q23": lambda: (["return_rate_pct"], [[pct(sum(ln["ret_units"] for ln in L), sum(ln["qty"] for ln in L))]]),
        "R_Q24": lambda: (["collected_payments_inr"], [[inr(sum(p["amount"] for p in raw.payments if p["status"] == "success"))]]),
        "R_Q25": q25,
        "R_Q26": lambda: (["cancellation_rate_pct"],
                          [[pct(sum(1 for o in raw.orders.values() if o["status"] == "cancelled"), len(raw.orders))]]),
        "R_Q27": lambda: (["purchasing_customers"], [[len({o["customer"] for o in orders if o["year"] == 2026})]]),
        "R_Q28": q28,
        "R_S1_T1": lambda: _kv(["region", "net_revenue_inr"], by_region_year(2026)),
        "R_S1_T2": lambda: _kv(["region", "net_revenue_inr"], by_region_year(2026, "Electronics")),
        "R_S1_T3": s1_t3,
        "R_S2_T1": lambda: (["region", "net_revenue_inr"], [[r, inr(v)] for r, v in ranked(by_region_year())]),
        "R_S2_T2": lambda: (["product_name", "net_revenue_inr"], [[p, inr(v)] for p, v in ranked(products_in_best_region())[:3]]),
        "R_S2_T3": lambda: (["product_name", "net_revenue_inr"], [[p, inr(v)] for p, v in ranked(products_in_best_region(), reverse=False)[:3]]),
        "R_S3_T1": lambda: _kv(["channel", "completed_orders"], orders_by("channel", None), int),
        "R_S3_T2": lambda: _kv(["channel", "completed_orders"], orders_by("channel", 2026), int),
        "R_S3_T3": lambda: _kv(["region", "completed_orders"], orders_by("region", 2026), int),
        "R_S4_T1": lambda: (["completed_orders"], [[sum(1 for o in orders if o["year"] == 2025)]]),
        "R_S4_T2": lambda: (["completed_orders"], [[sum(1 for o in orders if o["year"] == 2026)]]),
    }


def _orders_per_quarter(orders: list[dict[str, Any]]) -> dict[str, int]:
    acc: dict[str, int] = defaultdict(int)
    for o in orders:
        d = o["date"]
        acc[f"{d[:4]}-Q{(int(d[5:7]) + 2) // 3}"] += 1
    return acc


# --------------------------------------------------------------------------- driver
def try_app_validator(con: sqlite3.Connection) -> Callable[[str], str] | None:
    """Optionally check each reference with the application's own SQL validator (if it exists)."""
    try:
        sys.path.insert(0, str(REPO_ROOT / "backend"))
        from app.security.validator import validate_sql  # type: ignore
    except ImportError:
        return None
    allowed = {r[0].lower() for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'")}

    def check(sql: str) -> str:
        res = validate_sql(sql, allowed)
        return "ok" if res.ok else f"BLOCKED:{res.category}"

    return check


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="write verified expected blocks into benchmark_questions.json")
    ap.add_argument("--db", type=Path, default=REPO_ROOT / "data" / "retail.db")
    ap.add_argument("--questions", type=Path, default=EVAL_DIR / "benchmark_questions.json")
    ap.add_argument("--references", type=Path, default=EVAL_DIR / "reference_queries.sql")
    args = ap.parse_args()

    refs = parse_reference_sql(args.references)
    doc = json.loads(args.questions.read_text(encoding="utf-8"))
    questions: list[dict[str, Any]] = doc["questions"]
    con = open_readonly(args.db)
    independent = build_independent(Raw(con))
    validator = try_app_validator(con)

    failures: list[str] = []
    warnings: list[str] = []
    verified: dict[str, Result] = {}
    print(f"{'reference':<10} {'rows':>5}  {'independent':<12} {'validator':<10} status")
    for rid, sql in refs.items():
        try:
            cols, rows = run_sql(con, sql)
        except sqlite3.Error as exc:
            failures.append(f"{rid}: SQL error {exc}")
            print(f"{rid:<10} {'-':>5}  {'-':<12} {'-':<10} FAIL (SQL error: {exc})")
            continue
        status, indep_state = "PASS", "n/a"
        item = next((q for q in questions if q.get("reference_sql_id") == rid), None)
        if rid in independent:
            icols, irows = independent[rid]()
            exp = {"type": "table", "columns": icols, "rows": irows, "ordered": bool(item and item["expected"].get("ordered")),
                   "tolerance": {"abs": 0.01, "rel": 0.0}}
            ok, msg = compare_results(exp, cols, rows)
            # compare_results allows prefix/extra rows only when asked; here both methods must be exactly equal
            if ok and len(irows) != len(rows):
                ok, msg = False, f"row count differs: SQL {len(rows)} vs python {len(irows)}"
            indep_state = "agree" if ok else "MISMATCH"
            if not ok:
                status = "FAIL"
                failures.append(f"{rid}: SQL vs independent python: {msg}\n    SQL   : {rows[:5]}\n    Python: {irows[:5]}")
        else:
            status = "FAIL"
            failures.append(f"{rid}: no independent recomputation implemented")
        vstate = validator(sql) if validator else "n/a"
        if vstate.startswith("BLOCKED"):
            # Not a value mismatch (the SQL is correct and read-only), but the application's own gateway
            # could not run this reference: surface it loudly as a WARNING for the validator owner.
            status = "PASS*"
            warnings.append(f"{rid}: the application's validator rejects this correct read-only SQL ({vstate}); sql={sql!r}")
        verified[rid] = (cols, rows)
        print(f"{rid:<10} {len(rows):>5}  {indep_state:<12} {vstate:<10} {status}")

    # --- structural checks on the benchmark file
    ids = [q["id"] for q in questions]
    if len(ids) != len(set(ids)):
        failures.append("duplicate question ids")
    used = {q["reference_sql_id"] for q in questions if q.get("reference_sql_id")}
    for q in questions:
        rid = q.get("reference_sql_id")
        if rid and rid not in refs:
            failures.append(f"{q['id']}: unknown reference_sql_id {rid}")
        if q.get("depends_on") and q["depends_on"] not in ids:
            failures.append(f"{q['id']}: depends_on {q['depends_on']} not found")
    for rid in refs:
        if rid not in used:
            failures.append(f"reference {rid} is not used by any question")
    counts: dict[str, int] = defaultdict(int)
    for q in questions:
        if q["expected"]["type"] in ("table", "scalar") or q.get("reference_sql_id"):
            counts[q["category"]] += 1
    for cat, need in REQUIRED_MIN.items():
        if counts[cat] < need:
            failures.append(f"category {cat}: {counts[cat]} < required {need}")
    seqs = {q["sequence_id"] for q in questions if q.get("sequence_id")}
    followups = [q for q in questions if q.get("depends_on")]
    if len(seqs) < 2 or len(followups) < 4:
        failures.append(f"need >=2 sequences and >=4 follow-ups, have {len(seqs)} / {len(followups)}")
    evaluated = [q for q in questions]
    if len(evaluated) < 34:
        failures.append(f"only {len(evaluated)} evaluated turns (<34)")

    print("\nPer category (evaluated turns):", dict(counts))
    print(f"Questions: {len(questions)}; references: {len(refs)}; independent second-method checks: "
          f"{sum(1 for r in refs if r in independent)}; sequences: {sorted(seqs)}; follow-up turns: {len(followups)}")

    if warnings:
        print("\nWARNINGS (PASS* rows): " + str(len(warnings)))
        for w in warnings:
            print(" - " + w[:300])
    if failures:
        print("\n" + "!" * 70 + "\nVERIFICATION FAILED\n" + "!" * 70)
        for f in failures:
            print(" -", f)
        return 1
    print("\nALL REFERENCES VERIFIED (SQL and independent Python agree).")

    if args.write:
        for q in questions:
            rid = q.get("reference_sql_id")
            if not rid:
                continue
            cols, rows = verified[rid]
            exp = q["expected"]
            exp["type"] = "scalar" if len(rows) == 1 and len(cols) == 1 else "table"
            exp["columns"], exp["rows"] = cols, rows
            if exp["type"] == "scalar":
                exp["key_columns"] = []
        doc["verification"] = {
            "db_sha256": file_sha256(args.db),
            "verified_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "references": len(refs),
            "independent_checks": sum(1 for r in refs if r in independent),
        }
        args.questions.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote verified expected blocks to {args.questions}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
