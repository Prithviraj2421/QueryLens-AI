"""Build and cross-check the UNSEEN final holdout (holdout_v2.json).

METHOD A: every reference query in reference_queries_v2.sql is executed read-only on data/retail.db.
METHOD B: pure Python over the RAW base tables (no views, no pandas) in integer paise.
Every answerable question has a method-B recomputation; any disagreement (or a column-name mismatch)
exits 1 and writes nothing. --write stores method-A columns/rows into holdout_v2.json (never typed by hand).
Without --write the stored expected blocks must equal a fresh method-A execution.

Usage: python evaluation/verify_holdout_v2.py [--write] [--db data/retail.db]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
REPO = EVAL_DIR.parent
sys.path.insert(0, str(REPO))
from evaluation.compare import compare_results  # noqa: E402
from evaluation.verify_references import open_readonly, parse_reference_sql, run_sql  # noqa: E402


def inr(p: int) -> float:
    return float((Decimal(p) / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def pct(n: int, d: int):
    if d == 0:
        return None
    return float((Decimal(100) * n / d).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def avg_inr(total_p: int, n: int):
    return None if n == 0 else float((Decimal(total_p) / n / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Raw:
    """Raw base tables only."""

    def __init__(self, con: sqlite3.Connection) -> None:
        def load(t):
            cur = con.execute(f"SELECT * FROM {t}")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]
        self.customers = {r["customer_id"]: r for r in load("customers")}
        self.stores = {r["store_id"]: r for r in load("stores")}
        self.products = {r["product_id"]: r for r in load("products")}
        self.orders = {r["order_id"]: r for r in load("orders")}
        self.items = load("order_items")
        self.payments = load("payments")
        self.returns = load("returns")
        ref_p, ref_u = defaultdict(int), defaultdict(int)
        for r in self.returns:
            if r["return_status"] == "approved":
                ref_p[r["order_item_id"]] += r["refund_amount_paise"]
                ref_u[r["order_item_id"]] += r["returned_quantity"]
        self.lines = []  # completed lines, all in paise
        for it in self.items:
            o = self.orders[it["order_id"]]
            if o["order_status"] != "completed":
                continue
            c, s, p = self.customers[o["customer_id"]], self.stores[o["store_id"]], self.products[it["product_id"]]
            gross = it["quantity"] * it["unit_price_paise"]
            disc = it["discount_amount_paise"]
            refund = ref_p.get(it["order_item_id"], 0)
            self.lines.append({
                "order_id": o["order_id"], "month": o["order_date"][:7], "year": int(o["order_date"][:4]),
                "quarter": o["order_date"][:4] + "-Q" + str((int(o["order_date"][5:7]) + 2) // 3),
                "channel": o["channel"], "segment": c["segment"], "state": c["state"],
                "store_id": s["store_id"], "store_name": s["store_name"], "region": s["region"],
                "store_type": s["store_type"], "product_id": p["product_id"], "product_name": p["product_name"],
                "category": p["category"], "subcategory": p["subcategory"], "qty": it["quantity"],
                "gross": gross, "disc": disc, "net_sales": gross - disc, "net_rev": gross - disc - refund,
                "ret_units": ref_u.get(it["order_item_id"], 0)})
        self.order_net = defaultdict(int)  # completed order -> net sales paise
        for l in self.lines:
            self.order_net[l["order_id"]] += l["net_sales"]


def grp(lines, key, val):
    out = defaultdict(int)
    for l in lines:
        out[key(l)] += val(l)
    return out


def rev(lines, key):
    return grp(lines, key, lambda l: l["net_rev"])


def rrate(lines, key):
    u, r = grp(lines, key, lambda l: l["qty"]), grp(lines, key, lambda l: l["ret_units"])
    return {k: pct(r[k], u[k]) for k in u}


def tbl(d, order=None, limit=None):
    items = list(d.items())
    if order == "desc":
        items.sort(key=lambda kv: (-kv[1], kv[0] if not isinstance(kv[0], tuple) else kv[0]))
    elif order == "asc":
        items.sort(key=lambda kv: (kv[1], kv[0]))
    else:
        items.sort(key=lambda kv: kv[0])
    return items[:limit] if limit else items


def method_b(R: Raw) -> dict:
    L = R.lines
    B = {}
    B["R_H01"] = (["beauty_products"], [[sum(1 for p in R.products.values() if p["category"] == "Beauty")]])
    B["R_H02"] = (["total_refund_inr"], [[inr(sum(r["refund_amount_paise"] for r in R.returns if r["return_status"] == "approved"))]])

    oid = {l["order_id"]: l for l in L}  # one representative line per completed order
    B["R_H03"] = (["online_order_share_pct"], [[pct(sum(1 for l in oid.values() if l["channel"] == "online"), len(oid))]])
    B["R_H04"] = (["discount_rate_pct"], [[pct(sum(l["disc"] for l in L), sum(l["gross"] for l in L))]])
    B["R_H05"] = (["pending_orders"], [[sum(1 for o in R.orders.values() if o["order_status"] == "pending")]])
    pays = [p for p in R.payments if p["payment_status"] == "success"]
    d = defaultdict(int)
    for p in pays:
        d[p["payment_method"]] += p["payment_amount_paise"]
    B["R_H06"] = (["payment_method", "collected_inr"], [[k, inr(v)] for k, v in tbl(d, "desc")])
    d = Counter(p["payment_method"] for p in R.payments if p["payment_status"] == "failed")
    B["R_H07"] = (["payment_method", "failed_attempts"], [[k, v] for k, v in tbl(d, "desc")])
    d = Counter(r["return_reason"] for r in R.returns if r["return_status"] == "approved")
    B["R_H08"] = (["return_reason", "approved_returns"], [[k, v] for k, v in tbl(d, "desc")])
    sr = rev(L, lambda l: l["store_name"])
    B["R_H09"] = (["store_name", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(sr, "desc", 3)])
    B["R_H29"] = (["store_name", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(sr, "desc", 5)])
    pr = rev(L, lambda l: l["product_name"])
    B["R_H10"] = (["product_name", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(pr, "asc", 5)])
    B["R_H11"] = (["net_revenue_inr"], [[inr(sum(l["net_rev"] for l in L if l["state"] == "Maharashtra"))]])
    B["R_H12"] = (["completed_orders"], [[sum(1 for l in oid.values() if l["segment"] == "Premium" and l["channel"] == "online")]])
    sm = [l for l in L if l["subcategory"] == "Smartphones"]
    B["R_H13"] = (["return_rate_pct"], [[pct(sum(l["ret_units"] for l in sm), sum(l["qty"] for l in sm))]])
    d = Counter(l["month"] for l in oid.values() if l["year"] == 2025)
    B["R_H14"] = (["order_month", "completed_orders"], [[k, v] for k, v in tbl(d)])
    d = rev([l for l in L if l["year"] == 2025], lambda l: l["quarter"])
    B["R_H15"] = (["order_quarter", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(d)])
    region = {l["store_name"]: l["region"] for l in L}
    B["R_H16"] = (["store_name", "region", "net_revenue_inr"], [[k, region[k], inr(v)] for k, v in tbl(sr, "desc")])
    d = Counter(c["segment"] for c in R.customers.values())
    B["R_H17"] = (["segment", "registered_customers"], [[k, v] for k, v in tbl(d)])
    d = Counter(p["payment_method"] for p in pays)
    B["R_H18"] = (["payment_method", "successful_payments"], [[k, v] for k, v in tbl(d, "desc")])
    on = [o for o in oid if oid[o]["channel"] == "online"]
    B["R_H19"] = (["average_order_value_inr"], [[avg_inr(sum(R.order_net[o] for o in on), len(on))]])
    d = rev(L, lambda l: (l["segment"], l["channel"]))
    B["R_H20"] = (["customer_segment", "channel", "net_revenue_inr"], [[k[0], k[1], inr(v)] for k, v in tbl(d)])
    tot, can = Counter(), Counter()
    for o in R.orders.values():
        tot[o["channel"]] += 1
        can[o["channel"]] += o["order_status"] == "cancelled"
    B["R_H21"] = (["channel", "cancellation_rate_pct"], [[k, pct(can[k], tot[k])] for k in sorted(tot)])
    st_sum, st_n = defaultdict(int), Counter()
    for o, l in oid.items():
        st_sum[l["store_type"]] += R.order_net[o]
        st_n[l["store_type"]] += 1
    av = {k: avg_inr(st_sum[k], st_n[k]) for k in st_sum}
    B["R_H22"] = (["store_type", "average_order_value_inr"], [[k, v] for k, v in sorted(av.items(), key=lambda kv: (-kv[1], kv[0]))])
    B["R_H23"] = (["customers_signed_up"], [[sum(1 for c in R.customers.values() if "2025-01-01" <= c["signup_date"] <= "2025-12-31")]])
    allc, failc = Counter(), Counter()
    for p in R.payments:
        allc[p["payment_method"]] += 1
        failc[p["payment_method"]] += p["payment_status"] == "failed"
    fr = {k: pct(failc[k], allc[k]) for k in allc}
    B["R_H24"] = (["payment_method", "failure_rate_pct"], [[k, v] for k, v in sorted(fr.items(), key=lambda kv: (-kv[1], kv[0]))])
    c25 = rev([l for l in L if l["year"] == 2025], lambda l: l["category"])
    B["R_H25"] = (["category", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(c25)])
    B["R_H26"] = (["category", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(rev([l for l in L if l["year"] == 2025 and l["region"] == "West"], lambda l: l["category"]))])
    B["R_H27"] = (["category", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(rev([l for l in L if l["year"] == 2026 and l["region"] == "West"], lambda l: l["category"]))])
    d = Counter(l["store_name"] for l in oid.values())
    B["R_H28"] = (["store_name", "completed_orders"], [[k, v] for k, v in tbl(d, "desc", 5)])
    B["R_H30"] = (["category", "return_rate_pct"], [[k, v] for k, v in tbl(rrate(L, lambda l: l["category"]))])
    B["R_H31"] = (["category", "return_rate_pct"], [[k, v] for k, v in tbl(rrate([l for l in L if l["channel"] == "online"], lambda l: l["category"]))])
    B["R_H32"] = (["category", "return_rate_pct"], [[k, v] for k, v in tbl(rrate([l for l in L if l["channel"] == "offline"], lambda l: l["category"]))])
    B["R_H33"] = (["order_month", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(rev([l for l in L if l["year"] == 2025], lambda l: l["month"]))])
    m26 = rev([l for l in L if l["year"] == 2026], lambda l: l["month"])
    B["R_H34"] = (["order_month", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(m26)])
    B["R_H35"] = (["order_month", "net_revenue_inr"], [[k, inr(v)] for k, v in tbl(m26, "desc")])
    return B


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--db", default=str(REPO / "data" / "retail.db"))
    args = ap.parse_args()
    path = EVAL_DIR / "holdout_v2.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    refs = parse_reference_sql(EVAL_DIR / "reference_queries_v2.sql")
    con = open_readonly(Path(args.db))
    B = method_b(Raw(con))
    errors: list[str] = []
    per_cat: Counter = Counter()
    verified = 0
    ids = [q["id"] for q in doc["questions"]]
    if len(ids) != len(set(ids)):
        errors.append("duplicate question ids")
    existing = {" ".join(q["question"].lower().split()) for q in json.loads((EVAL_DIR / "benchmark_questions.json").read_text("utf-8"))["questions"]}
    for q in doc["questions"]:
        per_cat[q["category"]] += 1
        if " ".join(q["question"].lower().split()) in existing:
            errors.append(f"{q['id']}: duplicates an existing benchmark question")
        if q["depends_on"] and q["depends_on"] not in ids:
            errors.append(f"{q['id']}: unknown depends_on")
        exp = q["expected"]
        if exp["type"] not in ("scalar", "table"):
            continue
        rid = q["reference_sql_id"]
        if rid not in refs:
            errors.append(f"{q['id']}: reference {rid} missing")
            continue
        cols, rows = run_sql(con, refs[rid])
        if rid in B:
            bcols, brows = B[rid]
            if [c.lower() for c in bcols] != [c.lower() for c in cols]:
                errors.append(f"{q['id']}: column mismatch SQL {cols} vs python {bcols}")
            probe = {"type": "table", "ordered": True, "key_columns": [], "tolerance": {"abs": 0.01, "rel": 0.0}}
            ok, msg = compare_results({**probe, "columns": bcols, "rows": brows}, cols, rows)
            if not ok:
                errors.append(f"{q['id']}: SQL vs independent Python MISMATCH: {msg}\n  sql={rows[:6]}\n  py ={brows[:6]}")
            else:
                verified += 1
        else:
            errors.append(f"{q['id']}: no independent recomputation")
        if exp["type"] == "scalar" and not (len(rows) == 1 and len(cols) == 1):
            errors.append(f"{q['id']}: scalar must be 1x1")
        if exp["type"] == "table" and not rows:
            errors.append(f"{q['id']}: empty expected table")
        if args.write:
            exp["columns"], exp["rows"] = cols, rows
        else:
            if exp.get("columns") != cols or exp.get("rows") != rows:
                errors.append(f"{q['id']}: stored expected differs from fresh execution (run --write)")
    if errors:
        print("VERIFICATION FAILED:\n" + "\n".join(errors))
        return 1
    if args.write:
        path.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote expected blocks to", path)
    print(f"OK: {len(doc['questions'])} questions; independently verified (SQL == pure-Python integer-paise): {verified}")
    print("by category:", dict(sorted(per_cat.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
