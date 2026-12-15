-- QueryLens benchmark reference queries (SQLite).
-- Format: each query starts with an id marker line (at-id, colon, reference id) and ends with a semicolon.
-- Every query was reviewed by hand against data/business_dictionary.json:
--   * revenue = net_revenue (net sales minus approved refunds) of COMPLETED orders  -> v_sales_lines
--   * order counts / AOV / customers use v_orders (completed orders only)
--   * cancelled / pending / failed analysis uses the base tables
--   * "top N" always has a deterministic tie-break
-- Expected results are produced by executing these queries (verify_references.py --write);
-- every query is ALSO recomputed in pure Python from the raw base tables in integer paise
-- (evaluation/verify_references.py) and the two methods must agree.

-- @id: R_Q01
SELECT COUNT(*) AS registered_customers FROM customers;

-- @id: R_Q02
SELECT ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines;

-- @id: R_Q03
SELECT COUNT(*) AS cancelled_orders FROM orders WHERE order_status = 'cancelled';

-- @id: R_Q04
SELECT COUNT(*) AS completed_orders FROM v_orders;

-- @id: R_Q05
SELECT ROUND(SUM(gross_profit_inr), 2) AS gross_profit_inr FROM v_sales_lines;

-- @id: R_Q06
SELECT ROUND(SUM(discount_inr), 2) AS total_discount_inr FROM v_sales_lines;

-- @id: R_Q07
SELECT product_name, category, ROUND(unit_price_paise / 100.0, 2) AS unit_price_inr
FROM products
ORDER BY unit_price_paise DESC, product_name
LIMIT 5;

-- @id: R_Q08
SELECT c.customer_name, ROUND(SUM(l.net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines l
JOIN customers c ON c.customer_id = l.customer_id
GROUP BY c.customer_id, c.customer_name
ORDER BY SUM(l.net_revenue_inr) DESC, c.customer_id
LIMIT 10;

-- @id: R_Q09
SELECT product_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE category = 'Electronics'
GROUP BY product_name
ORDER BY SUM(net_revenue_inr) DESC, product_name;

-- @id: R_Q10
-- "Order value" = net sales of the order (the AOV basis in the dictionary).
SELECT order_id, order_date, net_sales_inr AS order_value_inr
FROM v_orders
WHERE channel = 'online' AND order_year = 2026
ORDER BY net_sales_inr DESC, order_id
LIMIT 10;

-- @id: R_Q11
SELECT region, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
GROUP BY region
ORDER BY SUM(net_revenue_inr) DESC, region
LIMIT 1;

-- @id: R_Q12
SELECT category, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr, ROUND(SUM(gross_profit_inr), 2) AS gross_profit_inr
FROM v_sales_lines
GROUP BY category;

-- @id: R_Q13
SELECT customer_segment, ROUND(SUM(gross_profit_inr), 2) AS gross_profit_inr
FROM v_sales_lines
GROUP BY customer_segment
ORDER BY SUM(gross_profit_inr) DESC, customer_segment
LIMIT 1;

-- @id: R_Q14
SELECT channel, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
GROUP BY channel;

-- @id: R_Q15
-- Return rate = approved returned units / units sold (completed orders), in percent.
SELECT category, ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct
FROM v_sales_lines
GROUP BY category
ORDER BY 100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0) DESC, category
LIMIT 1;

-- @id: R_Q16
SELECT customer_state, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
GROUP BY customer_state
ORDER BY SUM(net_revenue_inr) DESC, customer_state
LIMIT 5;

-- @id: R_Q17
SELECT order_month, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE order_year = 2026
GROUP BY order_month
ORDER BY order_month;

-- @id: R_Q18
SELECT order_quarter, COUNT(*) AS completed_orders
FROM v_orders
GROUP BY order_quarter
ORDER BY order_quarter;

-- @id: R_Q19
SELECT order_month, channel, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE order_year = 2026
GROUP BY order_month, channel;

-- @id: R_Q20
SELECT order_month, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
GROUP BY order_month
ORDER BY SUM(net_revenue_inr) DESC, order_month
LIMIT 1;

-- @id: R_Q21
-- AOV = average net sales per completed order (dictionary: average_order_value).
SELECT ROUND(AVG(net_sales_inr), 2) AS average_order_value_inr FROM v_orders;

-- @id: R_Q22
WITH per_customer AS (
  SELECT customer_id, COUNT(*) AS n_orders FROM v_orders GROUP BY customer_id
)
SELECT ROUND(100.0 * SUM(CASE WHEN n_orders >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS repeat_customer_rate_pct
FROM per_customer;

-- @id: R_Q23
SELECT ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct FROM v_sales_lines;

-- @id: R_Q24
SELECT ROUND(SUM(payment_amount_paise) / 100.0, 2) AS collected_payments_inr
FROM payments
WHERE payment_status = 'success';

-- @id: R_Q25
-- Decline = revenue 2025 - revenue 2026 (2026 is an 11-month partial year; flagged in notes).
WITH r AS (
  SELECT product_name,
         SUM(CASE WHEN order_year = 2025 THEN net_revenue_inr ELSE 0 END) AS rev_2025,
         SUM(CASE WHEN order_year = 2026 THEN net_revenue_inr ELSE 0 END) AS rev_2026
  FROM v_sales_lines
  GROUP BY product_id, product_name
)
SELECT product_name,
       ROUND(rev_2025 - rev_2026, 2) AS revenue_decline_inr
FROM r
WHERE rev_2025 > rev_2026
ORDER BY rev_2025 - rev_2026 DESC, product_name
LIMIT 5;

-- @id: R_Q26
-- Cancellation rate = cancelled orders / ALL orders placed (completed + cancelled + pending).
SELECT ROUND(100.0 * SUM(CASE WHEN order_status = 'cancelled' THEN 1 ELSE 0 END) / COUNT(*), 2) AS cancellation_rate_pct
FROM orders;

-- @id: R_Q27
SELECT COUNT(DISTINCT customer_id) AS purchasing_customers FROM v_orders WHERE order_year = 2026;

-- @id: R_Q28
SELECT region,
       ROUND(100.0 * SUM(net_revenue_inr) / (SELECT SUM(net_revenue_inr) FROM v_sales_lines), 2) AS revenue_share_pct
FROM v_sales_lines
GROUP BY region;

-- ---------------------------------------------------------------- multi-turn sequences
-- S1: region revenue 2026 -> only Electronics -> compare with previous year
-- @id: R_S1_T1
SELECT region, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE order_year = 2026
GROUP BY region;

-- @id: R_S1_T2
SELECT region, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE order_year = 2026 AND category = 'Electronics'
GROUP BY region;

-- @id: R_S1_T3
SELECT region,
       ROUND(SUM(CASE WHEN order_year = 2026 THEN net_revenue_inr ELSE 0 END), 2) AS revenue_2026_inr,
       ROUND(SUM(CASE WHEN order_year = 2025 THEN net_revenue_inr ELSE 0 END), 2) AS revenue_2025_inr
FROM v_sales_lines
WHERE category = 'Electronics' AND order_year IN (2025, 2026)
GROUP BY region;

-- S2: rank regions -> top three products in best region -> bottom three there
-- @id: R_S2_T1
SELECT region, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
GROUP BY region
ORDER BY SUM(net_revenue_inr) DESC, region;

-- @id: R_S2_T2
SELECT product_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE region = (SELECT region FROM v_sales_lines GROUP BY region ORDER BY SUM(net_revenue_inr) DESC, region LIMIT 1)
GROUP BY product_id, product_name
ORDER BY SUM(net_revenue_inr) DESC, product_name
LIMIT 3;

-- @id: R_S2_T3
SELECT product_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr
FROM v_sales_lines
WHERE region = (SELECT region FROM v_sales_lines GROUP BY region ORDER BY SUM(net_revenue_inr) DESC, region LIMIT 1)
GROUP BY product_id, product_name
ORDER BY SUM(net_revenue_inr) ASC, product_name
LIMIT 3;

-- S3: completed orders by channel -> only 2026 -> same by region
-- @id: R_S3_T1
SELECT channel, COUNT(*) AS completed_orders FROM v_orders GROUP BY channel;

-- @id: R_S3_T2
SELECT channel, COUNT(*) AS completed_orders FROM v_orders WHERE order_year = 2026 GROUP BY channel;

-- @id: R_S3_T3
SELECT region, COUNT(*) AS completed_orders FROM v_orders WHERE order_year = 2026 GROUP BY region;

-- S4: scalar follow-up
-- @id: R_S4_T1
SELECT COUNT(*) AS completed_orders FROM v_orders WHERE order_year = 2025;

-- @id: R_S4_T2
SELECT COUNT(*) AS completed_orders FROM v_orders WHERE order_year = 2026;
