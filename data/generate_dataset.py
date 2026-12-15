"""Deterministic generator for the fictional RetailIQ dataset.

Usage (from repo root):  python data/generate_dataset.py
Outputs: data/retail.db and data/dataset_summary.json

Everything is fictional. A fixed seed makes the output byte-for-byte reproducible
(the summary records a content hash that tests compare against).

Money is generated and stored as INTEGER paise, never floats.
Documented business patterns baked in (see data/DATA_DICTIONARY.md):
  * Regional differences  - West/South sell more than North/East.
  * Seasonality           - festive peak Oct/Nov, mild Dec, dip Feb.
  * Growth + category mix - 2026 grows overall; Fashion and Sports DECLINE vs 2025.
  * Repeat customers      - heavy-tailed customer weights.
  * Discounts             - higher in festive months and for some categories.
  * Cancelled orders, failed/retried payments, pending recent orders.
  * Returns               - category-dependent, approved/rejected, never exceed quantity sold.
"""
from __future__ import annotations

import hashlib
import json
import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SEED = 20260101
DATASET_VERSION = "retailiq-1.0"
AS_OF = date(2026, 11, 30)          # last day of data
START = date(2025, 1, 1)
N_CUSTOMERS, N_ORDERS, N_PRODUCTS = 500, 2000, 100

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "retail.db"
SCHEMA_PATH = ROOT / "schema.sql"
SUMMARY_PATH = ROOT / "dataset_summary.json"

FIRST = ["Aarav", "Vivaan", "Aditya", "Arjun", "Rohan", "Karan", "Siddharth", "Rahul", "Amit", "Vikram",
         "Ananya", "Diya", "Isha", "Kavya", "Meera", "Neha", "Priya", "Riya", "Sneha", "Tanvi",
         "Pooja", "Aditi", "Nikhil", "Manish", "Suresh", "Deepak", "Anjali", "Shreya", "Varun", "Harsh"]
LAST = ["Sharma", "Verma", "Gupta", "Iyer", "Nair", "Reddy", "Patel", "Shah", "Mehta", "Singh",
        "Khan", "Das", "Banerjee", "Chatterjee", "Joshi", "Kulkarni", "Menon", "Pillai", "Rao", "Yadav"]

# city, state, region
CITIES = [
    ("Mumbai", "Maharashtra", "West"), ("Pune", "Maharashtra", "West"), ("Ahmedabad", "Gujarat", "West"),
    ("Delhi", "Delhi", "North"), ("Gurugram", "Haryana", "North"), ("Jaipur", "Rajasthan", "North"),
    ("Lucknow", "Uttar Pradesh", "North"), ("Bengaluru", "Karnataka", "South"), ("Chennai", "Tamil Nadu", "South"),
    ("Hyderabad", "Telangana", "South"), ("Kochi", "Kerala", "South"), ("Kolkata", "West Bengal", "East"),
    ("Bhubaneswar", "Odisha", "East"), ("Patna", "Bihar", "East"), ("Guwahati", "Assam", "East"),
]
# 12 stores: city, type
STORES = [
    ("Mumbai", "Flagship"), ("Pune", "Mall"), ("Ahmedabad", "High Street"),
    ("Delhi", "Flagship"), ("Gurugram", "Mall"), ("Jaipur", "High Street"),
    ("Bengaluru", "Flagship"), ("Chennai", "Mall"), ("Hyderabad", "High Street"),
    ("Kolkata", "Flagship"), ("Bhubaneswar", "Mall"), ("Patna", "High Street"),
]
REGION_WEIGHT = {"West": 1.35, "South": 1.2, "North": 1.0, "East": 0.65}
SEGMENTS = (["Consumer"] * 70 + ["Premium"] * 18 + ["Small Business"] * 12)

# category -> (subcategory list, price range in INR, cost ratio range, discount propensity, return rate)
CATALOG = {
    "Electronics": (["Smartphones", "Laptops", "Audio", "Wearables", "Accessories"], (1500, 80000), (0.78, 0.9), 0.10, 0.08),
    "Fashion": (["Men's Wear", "Women's Wear", "Footwear", "Kids' Wear"], (400, 6000), (0.45, 0.6), 0.25, 0.12),
    "Home & Kitchen": (["Cookware", "Furniture", "Decor", "Appliances"], (300, 15000), (0.55, 0.72), 0.15, 0.05),
    "Grocery": (["Staples", "Snacks", "Beverages"], (40, 900), (0.8, 0.9), 0.05, 0.015),
    "Beauty": (["Skincare", "Haircare", "Fragrance"], (150, 3500), (0.4, 0.55), 0.20, 0.05),
    "Sports": (["Fitness", "Outdoor", "Team Sports"], (300, 12000), (0.55, 0.7), 0.15, 0.06),
}
N_PER_CATEGORY = {"Electronics": 22, "Fashion": 24, "Home & Kitchen": 18, "Grocery": 12, "Beauty": 14, "Sports": 10}
# category popularity multipliers for 2025 vs 2026 (creates documented growth/decline)
CATEGORY_YEAR_WEIGHT = {
    2025: {"Electronics": 1.0, "Fashion": 1.0, "Home & Kitchen": 1.0, "Grocery": 1.0, "Beauty": 1.0, "Sports": 1.0},
    2026: {"Electronics": 1.35, "Fashion": 0.7, "Home & Kitchen": 1.1, "Grocery": 1.05, "Beauty": 1.2, "Sports": 0.8},
}
# regional category tilt
REGION_CATEGORY_TILT = {
    "West": {"Electronics": 1.2, "Fashion": 1.1}, "South": {"Electronics": 1.15, "Home & Kitchen": 1.1},
    "North": {"Fashion": 1.15, "Grocery": 1.1}, "East": {"Grocery": 1.25, "Beauty": 1.1},
}
MONTH_WEIGHT = {1: 0.9, 2: 0.8, 3: 0.95, 4: 0.9, 5: 1.0, 6: 0.9, 7: 0.9, 8: 1.05, 9: 1.0, 10: 1.45, 11: 1.55, 12: 1.2}
FESTIVE_MONTHS = {10, 11, 1}
ADJ = ["Classic", "Urban", "Prime", "Eco", "Smart", "Royal", "Active", "Pure", "Nova", "Zen", "Swift", "Bold"]
NOUNS = {
    "Smartphones": ["Phone X", "Phone Lite", "Phone Max"], "Laptops": ["Laptop Air", "Laptop Pro", "Notebook 14"],
    "Audio": ["Earbuds", "Headphones", "Speaker"], "Wearables": ["Smartwatch", "Fitness Band"],
    "Accessories": ["Charger", "Power Bank", "Cable Pack"],
    "Men's Wear": ["Shirt", "Jeans", "Jacket"], "Women's Wear": ["Kurta", "Dress", "Top"],
    "Footwear": ["Sneakers", "Sandals", "Boots"], "Kids' Wear": ["T-Shirt Set", "Frock", "Shorts"],
    "Cookware": ["Pan Set", "Pressure Cooker", "Kadhai"], "Furniture": ["Study Chair", "Bookshelf", "Side Table"],
    "Decor": ["Wall Art", "Table Lamp", "Cushion Set"], "Appliances": ["Mixer Grinder", "Air Fryer", "Kettle"],
    "Staples": ["Basmati Rice 5kg", "Atta 10kg", "Toor Dal 1kg"], "Snacks": ["Namkeen Pack", "Biscuit Box", "Roasted Nuts"],
    "Beverages": ["Tea Leaves", "Coffee Beans", "Fruit Juice Pack"], "Skincare": ["Face Serum", "Moisturiser", "Sunscreen"],
    "Haircare": ["Shampoo", "Hair Oil", "Conditioner"], "Fragrance": ["Perfume", "Body Mist", "Deodorant"],
    "Fitness": ["Yoga Mat", "Dumbbell Set", "Resistance Bands"], "Outdoor": ["Trekking Bag", "Camping Tent", "Water Bottle"],
    "Team Sports": ["Cricket Bat", "Football", "Badminton Racket"],
}
PAYMENT_METHODS = ["UPI", "Credit Card", "Debit Card", "Net Banking", "Wallet", "Cash on Delivery"]
PAYMENT_WEIGHTS = [38, 20, 15, 8, 9, 10]
RETURN_REASONS = {
    "Fashion": [("Size/fit issue", 50), ("Not as described", 20), ("Changed mind", 20), ("Defective", 10)],
    "Electronics": [("Defective", 50), ("Not as described", 20), ("Wrong item", 15), ("Changed mind", 15)],
    "default": [("Defective", 30), ("Not as described", 25), ("Wrong item", 15), ("Changed mind", 30)],
}


def wchoice(rng: random.Random, items, weights):
    return rng.choices(items, weights=weights, k=1)[0]


def build() -> dict:
    rng = random.Random(SEED)
    region_of_city = {c: r for c, _, r in CITIES}

    # ---- stores -----------------------------------------------------------------
    stores = []
    for i, (city, stype) in enumerate(STORES, start=1):
        stores.append((i, f"RetailIQ {city} {stype}", city, region_of_city[city], stype))
    stores_by_region: dict[str, list[int]] = {}
    for sid, _, _, region, _ in stores:
        stores_by_region.setdefault(region, []).append(sid)
    store_region = {s[0]: s[3] for s in stores}

    # ---- customers --------------------------------------------------------------
    customers = []
    for cid in range(1, N_CUSTOMERS + 1):
        city, state, _ = wchoice(rng, CITIES, [REGION_WEIGHT[c[2]] for c in CITIES])
        name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
        signup = date(2023, 1, 1) + timedelta(days=rng.randint(0, (date(2026, 10, 31) - date(2023, 1, 1)).days))
        customers.append((cid, name, rng.choice(SEGMENTS), city, state, signup.isoformat()))
    cust_region = {c[0]: region_of_city[c[3]] for c in customers}
    # heavy-tailed purchase propensity -> repeat customers; ~8% never buy
    cust_weight = {c[0]: (0.0 if rng.random() < 0.08 else rng.paretovariate(1.6)) for c in customers}
    cust_signup = {c[0]: date.fromisoformat(c[5]) for c in customers}

    # ---- products ---------------------------------------------------------------
    products = []
    used = set()
    pid = 1
    for cat, n in N_PER_CATEGORY.items():
        subs, (lo, hi), (clo, chi), _, _ = CATALOG[cat]
        for k in range(n):
            sub = subs[k % len(subs)]
            while True:
                name = f"{rng.choice(ADJ)} {rng.choice(NOUNS[sub])}"
                if name not in used:
                    used.add(name)
                    break
            # log-uniform price so cheap items are common; rounded to whole rupees ending 9 (e.g. 1,499)
            price_inr = int(round(lo * ((hi / lo) ** rng.random()), -1)) - 1 if hi > 100 else int(lo + (hi - lo) * rng.random())
            price_inr = max(price_inr, lo)
            price = price_inr * 100
            cost = int(price * rng.uniform(clo, chi))
            products.append((pid, name, cat, sub, price, cost))
            pid += 1
    assert len(products) == N_PRODUCTS
    by_cat: dict[str, list[tuple]] = {}
    for p in products:
        by_cat.setdefault(p[2], []).append(p)

    # ---- orders -----------------------------------------------------------------
    days = (AS_OF - START).days + 1
    day_weights = []
    for d in range(days):
        dt = START + timedelta(days=d)
        growth = 1.0 + 0.25 * (d / days)                      # gentle upward trend
        dow = 1.15 if dt.weekday() >= 5 else 1.0               # weekend uplift
        day_weights.append(MONTH_WEIGHT[dt.month] * growth * dow)
    order_dates = sorted(START + timedelta(days=d) for d in rng.choices(range(days), weights=day_weights, k=N_ORDERS))

    cust_ids = [c[0] for c in customers]
    orders, items, payments = [], [], []
    item_id = pay_id = 1
    for oid, odate in enumerate(order_dates, start=1):
        eligible = [c for c in cust_ids if cust_weight[c] > 0 and cust_signup[c] <= odate]
        cid = wchoice(rng, eligible, [cust_weight[c] for c in eligible])
        channel = "online" if rng.random() < 0.55 else "offline"
        home_region = cust_region[cid]
        if rng.random() < 0.8:
            region = home_region
        else:
            region = wchoice(rng, list(REGION_WEIGHT), list(REGION_WEIGHT.values()))
        sid = rng.choice(stores_by_region[region])
        region = store_region[sid]
        # status
        if (AS_OF - odate).days <= 7 and rng.random() < 0.7:
            status = "pending"
        else:
            status = "cancelled" if rng.random() < 0.09 else "completed"
        orders.append((oid, cid, sid, odate.isoformat(), channel, status))

        # items
        n_lines = wchoice(rng, [1, 2, 3, 4, 5, 6], [30, 28, 20, 12, 6, 4])
        cat_w = {}
        for cat in CATALOG:
            cat_w[cat] = (CATEGORY_YEAR_WEIGHT[odate.year][cat] * REGION_CATEGORY_TILT[region].get(cat, 1.0)
                          * (1.0 + 0.2 * (cat == "Electronics" and odate.month in (10, 11))))
        chosen: set[int] = set()
        order_net = 0
        for _ in range(n_lines):
            for _try in range(10):
                cat = wchoice(rng, list(cat_w), list(cat_w.values()))
                prod = rng.choice(by_cat[cat])
                if prod[0] not in chosen:
                    chosen.add(prod[0])
                    break
            else:
                continue
            qty = rng.randint(1, 5) if cat == "Grocery" else wchoice(rng, [1, 2, 3], [70, 22, 8])
            if cat == "Electronics" and prod[4] > 3_000_000:
                qty = 1
            propensity = CATALOG[cat][3]
            festive = 1.6 if odate.month in FESTIVE_MONTHS else 1.0
            if rng.random() < min(0.9, propensity * 3 * festive):
                pct = wchoice(rng, [5, 10, 15, 20, 30], [30, 30, 20, 15, 5])
            else:
                pct = 0
            gross = qty * prod[4]
            discount = gross * pct // 100
            items.append((item_id, oid, prod[0], qty, prod[4], prod[5], discount))
            order_net += gross - discount
            item_id += 1

        # payments (amount = order net total; failed attempts carry the same amount)
        method = wchoice(rng, PAYMENT_METHODS, PAYMENT_WEIGHTS)
        pday = odate
        if status == "completed":
            if rng.random() < 0.08:                       # one failed attempt, then success
                m2 = wchoice(rng, PAYMENT_METHODS, PAYMENT_WEIGHTS)
                payments.append((pay_id, oid, m2, order_net, "failed", pday.isoformat())); pay_id += 1
            payments.append((pay_id, oid, method, order_net, "success", pday.isoformat())); pay_id += 1
        elif status == "cancelled":
            if rng.random() < 0.55:
                payments.append((pay_id, oid, method, order_net, "failed", pday.isoformat())); pay_id += 1
        else:
            payments.append((pay_id, oid, method, order_net, "pending", pday.isoformat())); pay_id += 1

    # ---- returns ----------------------------------------------------------------
    order_info = {o[0]: o for o in orders}
    prod_cat = {p[0]: p[2] for p in products}
    returns = []
    rid = 1
    for it in items:
        iid, oid, prod_id, qty, price, cost, disc = it
        o = order_info[oid]
        if o[5] != "completed":
            continue
        cat = prod_cat[prod_id]
        if rng.random() >= CATALOG[cat][4] * 0.75:
            continue
        rq = rng.randint(1, qty)
        rdate = date.fromisoformat(o[3]) + timedelta(days=rng.randint(2, 30))
        if rdate > AS_OF:
            continue
        reasons = RETURN_REASONS.get(cat, RETURN_REASONS["default"])
        reason = wchoice(rng, [r for r, _ in reasons], [w for _, w in reasons])
        approved = rng.random() < 0.88
        net_line = qty * price - disc
        refund = (net_line * rq // qty) if approved else 0
        returns.append((rid, iid, rq, refund, reason, rdate.isoformat(), "approved" if approved else "rejected"))
        rid += 1

    return dict(customers=customers, stores=stores, products=products, orders=orders,
                order_items=items, payments=payments, returns=returns)


def write_db(data: dict, path: Path = DB_PATH) -> None:
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    con.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    order = ["customers", "stores", "products", "orders", "order_items", "payments", "returns"]
    for t in order:
        rows = data[t]
        ph = ",".join("?" * len(rows[0]))
        con.executemany(f"INSERT INTO {t} VALUES ({ph})", rows)   # table names are constants above
    con.commit()
    con.execute("VACUUM")
    con.close()


def content_hash(data: dict) -> str:
    h = hashlib.sha256()
    for t in sorted(data):
        h.update(t.encode())
        for r in data[t]:
            h.update(repr(r).encode())
    return h.hexdigest()


def summarise(path: Path, data: dict) -> dict:
    con = sqlite3.connect(path)
    q = lambda s: con.execute(s).fetchall()
    counts = {t: q(f"SELECT COUNT(*) FROM {t}")[0][0] for t in
              ["customers", "stores", "products", "orders", "order_items", "payments", "returns"]}
    summary = {
        "dataset_version": DATASET_VERSION, "seed": SEED, "as_of": AS_OF.isoformat(),
        "date_range": {"first_order": q("SELECT MIN(order_date) FROM orders")[0][0],
                       "last_order": q("SELECT MAX(order_date) FROM orders")[0][0]},
        "row_counts": counts, "content_sha256": content_hash(data),
        "order_status_counts": dict(q("SELECT order_status, COUNT(*) FROM orders GROUP BY 1")),
        "payment_status_counts": dict(q("SELECT payment_status, COUNT(*) FROM payments GROUP BY 1")),
        "return_status_counts": dict(q("SELECT return_status, COUNT(*) FROM returns GROUP BY 1")),
        "money_unit": "integer paise in tables; INR (REAL, 2dp) in v_* views",
        "net_revenue_by_year_inr": {str(y): v for y, v in q("SELECT order_year, ROUND(SUM(net_revenue_inr),2) FROM v_sales_lines GROUP BY 1")},
    }
    con.close()
    return summary


def main() -> None:
    data = build()
    write_db(data)
    summary = summarise(DB_PATH, data)
    SUMMARY_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
