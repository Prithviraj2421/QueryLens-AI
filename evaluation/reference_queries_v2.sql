-- QueryLens FINAL HOLDOUT (v2) reference queries (SQLite), hand-written against data/business_dictionary.json.
-- Same conventions as reference_queries.sql: revenue = net_revenue of completed orders (v_sales_lines),
-- order counts/AOV via v_orders, cancelled/pending/failed analysis via base tables, deterministic tie-breaks.
-- Expected blocks are produced ONLY by executing these (verify_holdout_v2.py --write) and are recomputed
-- independently in pure Python from raw tables in integer paise.

-- @id: R_H01
SELECT COUNT(*) AS beauty_products FROM products WHERE category = 'Beauty';

-- @id: R_H02
SELECT ROUND(SUM(refund_amount_paise) / 100.0, 2) AS total_refund_inr FROM returns WHERE return_status = 'approved';

-- @id: R_H03
SELECT ROUND(100.0 * SUM(CASE WHEN channel = 'online' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS online_order_share_pct FROM v_orders;

-- @id: R_H04
SELECT ROUND(100.0 * SUM(discount_inr) / NULLIF(SUM(gross_sales_inr), 0), 2) AS discount_rate_pct FROM v_sales_lines;

-- @id: R_H05
SELECT COUNT(*) AS pending_orders FROM orders WHERE order_status = 'pending';

-- @id: R_H06
SELECT payment_method, ROUND(SUM(payment_amount_paise) / 100.0, 2) AS collected_inr FROM payments WHERE payment_status = 'success' GROUP BY payment_method ORDER BY collected_inr DESC, payment_method;

-- @id: R_H07
SELECT payment_method, COUNT(*) AS failed_attempts FROM payments WHERE payment_status = 'failed' GROUP BY payment_method ORDER BY failed_attempts DESC, payment_method;

-- @id: R_H08
SELECT return_reason, COUNT(*) AS approved_returns FROM returns WHERE return_status = 'approved' GROUP BY return_reason ORDER BY approved_returns DESC, return_reason;

-- @id: R_H09
SELECT store_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines GROUP BY store_id, store_name ORDER BY net_revenue_inr DESC, store_name LIMIT 3;

-- @id: R_H10
SELECT product_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines GROUP BY product_id, product_name ORDER BY net_revenue_inr ASC, product_name LIMIT 5;

-- @id: R_H11
SELECT ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE customer_state = 'Maharashtra';

-- @id: R_H12
SELECT COUNT(*) AS completed_orders FROM v_orders WHERE customer_segment = 'Premium' AND channel = 'online';

-- @id: R_H13
SELECT ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct FROM v_sales_lines WHERE subcategory = 'Smartphones';

-- @id: R_H14
SELECT order_month, COUNT(*) AS completed_orders FROM v_orders WHERE order_year = 2025 GROUP BY order_month ORDER BY order_month;

-- @id: R_H15
SELECT order_quarter, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2025 GROUP BY order_quarter ORDER BY order_quarter;

-- @id: R_H16
SELECT store_name, region, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines GROUP BY store_id, store_name, region ORDER BY net_revenue_inr DESC, store_name;

-- @id: R_H17
SELECT segment, COUNT(*) AS registered_customers FROM customers GROUP BY segment ORDER BY segment;

-- @id: R_H18
SELECT payment_method, COUNT(*) AS successful_payments FROM payments WHERE payment_status = 'success' GROUP BY payment_method ORDER BY successful_payments DESC, payment_method;

-- @id: R_H19
SELECT ROUND(AVG(net_sales_inr), 2) AS average_order_value_inr FROM v_orders WHERE channel = 'online';

-- @id: R_H20
SELECT customer_segment, channel, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines GROUP BY customer_segment, channel ORDER BY customer_segment, channel;

-- @id: R_H21
SELECT channel, ROUND(100.0 * SUM(CASE WHEN order_status = 'cancelled' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS cancellation_rate_pct FROM orders GROUP BY channel ORDER BY channel;

-- @id: R_H22
SELECT s.store_type, ROUND(AVG(o.net_sales_inr), 2) AS average_order_value_inr FROM v_orders o JOIN stores s ON s.store_id = o.store_id GROUP BY s.store_type ORDER BY average_order_value_inr DESC, s.store_type;

-- @id: R_H23
SELECT COUNT(*) AS customers_signed_up FROM customers WHERE signup_date BETWEEN '2025-01-01' AND '2025-12-31';

-- @id: R_H24
SELECT payment_method, ROUND(100.0 * SUM(CASE WHEN payment_status = 'failed' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS failure_rate_pct FROM payments GROUP BY payment_method ORDER BY failure_rate_pct DESC, payment_method;

-- @id: R_H25
SELECT category, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2025 GROUP BY category ORDER BY category;

-- @id: R_H26
SELECT category, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2025 AND region = 'West' GROUP BY category ORDER BY category;

-- @id: R_H27
SELECT category, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2026 AND region = 'West' GROUP BY category ORDER BY category;

-- @id: R_H28
SELECT store_name, COUNT(*) AS completed_orders FROM v_orders GROUP BY store_id, store_name ORDER BY completed_orders DESC, store_name LIMIT 5;

-- @id: R_H29
SELECT store_name, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines GROUP BY store_id, store_name ORDER BY net_revenue_inr DESC, store_name LIMIT 5;

-- @id: R_H30
SELECT category, ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct FROM v_sales_lines GROUP BY category ORDER BY category;

-- @id: R_H31
SELECT category, ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct FROM v_sales_lines WHERE channel = 'online' GROUP BY category ORDER BY category;

-- @id: R_H32
SELECT category, ROUND(100.0 * SUM(returned_units) / NULLIF(SUM(quantity), 0), 2) AS return_rate_pct FROM v_sales_lines WHERE channel = 'offline' GROUP BY category ORDER BY category;

-- @id: R_H33
SELECT order_month, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2025 GROUP BY order_month ORDER BY order_month;

-- @id: R_H34
SELECT order_month, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2026 GROUP BY order_month ORDER BY order_month;

-- @id: R_H35
SELECT order_month, ROUND(SUM(net_revenue_inr), 2) AS net_revenue_inr FROM v_sales_lines WHERE order_year = 2026 GROUP BY order_month ORDER BY net_revenue_inr DESC, order_month;
