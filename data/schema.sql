-- QueryLens / RetailIQ analytical schema (SQLite).
-- ALL money columns are INTEGER paise (1 INR = 100 paise) so that no floating point
-- arithmetic is used when the data is generated. Approved views (v_*) expose INR values.
PRAGMA foreign_keys = ON;

CREATE TABLE customers (
  customer_id   INTEGER PRIMARY KEY,
  customer_name TEXT NOT NULL,
  segment       TEXT NOT NULL CHECK (segment IN ('Consumer','Premium','Small Business')),
  city          TEXT NOT NULL,
  state         TEXT NOT NULL,
  signup_date   TEXT NOT NULL            -- ISO date YYYY-MM-DD
);

CREATE TABLE stores (
  store_id   INTEGER PRIMARY KEY,
  store_name TEXT NOT NULL UNIQUE,
  city       TEXT NOT NULL,
  region     TEXT NOT NULL CHECK (region IN ('North','South','East','West')),
  store_type TEXT NOT NULL CHECK (store_type IN ('Flagship','Mall','High Street'))
);

CREATE TABLE products (
  product_id       INTEGER PRIMARY KEY,
  product_name     TEXT NOT NULL UNIQUE,
  category         TEXT NOT NULL,
  subcategory      TEXT NOT NULL,
  unit_price_paise INTEGER NOT NULL CHECK (unit_price_paise > 0),
  unit_cost_paise  INTEGER NOT NULL CHECK (unit_cost_paise > 0)
);

CREATE TABLE orders (
  order_id     INTEGER PRIMARY KEY,
  customer_id  INTEGER NOT NULL REFERENCES customers(customer_id),
  store_id     INTEGER NOT NULL REFERENCES stores(store_id),
  order_date   TEXT NOT NULL,
  channel      TEXT NOT NULL CHECK (channel IN ('online','offline')),
  order_status TEXT NOT NULL CHECK (order_status IN ('completed','cancelled','pending'))
);

CREATE TABLE order_items (
  order_item_id         INTEGER PRIMARY KEY,
  order_id              INTEGER NOT NULL REFERENCES orders(order_id),
  product_id            INTEGER NOT NULL REFERENCES products(product_id),
  quantity              INTEGER NOT NULL CHECK (quantity > 0),
  unit_price_paise      INTEGER NOT NULL CHECK (unit_price_paise > 0),
  unit_cost_paise       INTEGER NOT NULL CHECK (unit_cost_paise > 0),
  discount_amount_paise INTEGER NOT NULL CHECK (discount_amount_paise >= 0),
  CHECK (discount_amount_paise <= quantity * unit_price_paise)
);

CREATE TABLE payments (
  payment_id           INTEGER PRIMARY KEY,
  order_id             INTEGER NOT NULL REFERENCES orders(order_id),
  payment_method       TEXT NOT NULL CHECK (payment_method IN ('UPI','Credit Card','Debit Card','Net Banking','Wallet','Cash on Delivery')),
  payment_amount_paise INTEGER NOT NULL CHECK (payment_amount_paise >= 0),
  payment_status       TEXT NOT NULL CHECK (payment_status IN ('success','failed','pending')),
  payment_date         TEXT NOT NULL
);

CREATE TABLE returns (
  return_id            INTEGER PRIMARY KEY,
  order_item_id        INTEGER NOT NULL REFERENCES order_items(order_item_id),
  returned_quantity    INTEGER NOT NULL CHECK (returned_quantity > 0),
  refund_amount_paise  INTEGER NOT NULL CHECK (refund_amount_paise >= 0),
  return_reason        TEXT NOT NULL,
  return_date          TEXT NOT NULL,
  return_status        TEXT NOT NULL CHECK (return_status IN ('approved','rejected'))
);

CREATE INDEX idx_customers_segment   ON customers(segment);
CREATE INDEX idx_orders_customer     ON orders(customer_id);
CREATE INDEX idx_orders_store        ON orders(store_id);
CREATE INDEX idx_orders_date         ON orders(order_date);
CREATE INDEX idx_order_items_order   ON order_items(order_id);
CREATE INDEX idx_order_items_product ON order_items(product_id);
CREATE INDEX idx_payments_order      ON payments(order_id);
CREATE INDEX idx_returns_item        ON returns(order_item_id);
CREATE INDEX idx_products_category   ON products(category);

-- ---------------------------------------------------------------------------
-- Approved analytical views. They hold the business logic in ONE place so that
-- "revenue" and "profit" cannot be defined differently by different queries.
-- Both views contain COMPLETED orders only (the revenue-recognised population).
-- Returns are pre-aggregated per order item (approved only) to avoid join fan-out.
-- ---------------------------------------------------------------------------
CREATE VIEW v_sales_lines AS
SELECT
  oi.order_item_id,
  o.order_id,
  o.order_date,
  substr(o.order_date,1,7)                                   AS order_month,
  CAST(substr(o.order_date,1,4) AS INTEGER)                  AS order_year,
  substr(o.order_date,1,4) || '-Q' || ((CAST(substr(o.order_date,6,2) AS INTEGER)+2)/3) AS order_quarter,
  o.channel,
  c.customer_id,
  c.segment                                                  AS customer_segment,
  c.city                                                     AS customer_city,
  c.state                                                    AS customer_state,
  s.store_id,
  s.store_name,
  s.city                                                     AS store_city,
  s.region,
  s.store_type,
  p.product_id,
  p.product_name,
  p.category,
  p.subcategory,
  oi.quantity,
  ROUND(oi.quantity * oi.unit_price_paise / 100.0, 2)        AS gross_sales_inr,
  ROUND(oi.discount_amount_paise / 100.0, 2)                 AS discount_inr,
  ROUND((oi.quantity * oi.unit_price_paise - oi.discount_amount_paise) / 100.0, 2) AS net_sales_inr,
  COALESCE(r.returned_units, 0)                              AS returned_units,
  ROUND(COALESCE(r.refund_paise, 0) / 100.0, 2)              AS refund_inr,
  ROUND((oi.quantity * oi.unit_price_paise - oi.discount_amount_paise - COALESCE(r.refund_paise, 0)) / 100.0, 2) AS net_revenue_inr,
  ROUND(oi.unit_cost_paise * (oi.quantity - COALESCE(r.returned_units, 0)) / 100.0, 2) AS cogs_inr,
  ROUND((oi.quantity * oi.unit_price_paise - oi.discount_amount_paise - COALESCE(r.refund_paise, 0)
         - oi.unit_cost_paise * (oi.quantity - COALESCE(r.returned_units, 0))) / 100.0, 2) AS gross_profit_inr
FROM order_items oi
JOIN orders    o ON o.order_id    = oi.order_id AND o.order_status = 'completed'
JOIN customers c ON c.customer_id = o.customer_id
JOIN stores    s ON s.store_id    = o.store_id
JOIN products  p ON p.product_id  = oi.product_id
LEFT JOIN (
  SELECT order_item_id,
         SUM(returned_quantity)   AS returned_units,
         SUM(refund_amount_paise) AS refund_paise
  FROM returns
  WHERE return_status = 'approved'
  GROUP BY order_item_id
) r ON r.order_item_id = oi.order_item_id;

CREATE VIEW v_orders AS
SELECT
  l.order_id,
  l.order_date,
  l.order_month,
  l.order_year,
  l.order_quarter,
  l.channel,
  l.customer_id,
  l.customer_segment,
  l.store_id,
  l.store_name,
  l.region,
  COUNT(*)                          AS line_count,
  SUM(l.quantity)                   AS units,
  ROUND(SUM(l.gross_sales_inr), 2)  AS gross_sales_inr,
  ROUND(SUM(l.discount_inr), 2)     AS discount_inr,
  ROUND(SUM(l.net_sales_inr), 2)    AS net_sales_inr,
  ROUND(SUM(l.refund_inr), 2)       AS refund_inr,
  ROUND(SUM(l.net_revenue_inr), 2)  AS net_revenue_inr,
  ROUND(SUM(l.gross_profit_inr), 2) AS gross_profit_inr,
  ROUND(COALESCE(MAX(pay.collected_paise), 0) / 100.0, 2) AS collected_inr
FROM v_sales_lines l
LEFT JOIN (
  SELECT order_id, SUM(payment_amount_paise) AS collected_paise
  FROM payments WHERE payment_status = 'success' GROUP BY order_id
) pay ON pay.order_id = l.order_id
GROUP BY l.order_id, l.order_date, l.order_month, l.order_year, l.order_quarter,
         l.channel, l.customer_id, l.customer_segment, l.store_id, l.store_name, l.region;
