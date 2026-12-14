SELECT order_id, 'order_items' AS table_name, price AS amount
FROM silver.order_items
WHERE price < 0

UNION ALL

SELECT order_id, 'order_items', freight_value
FROM silver.order_items
WHERE freight_value < 0

UNION ALL

SELECT order_id, 'order_payments', payment_value
FROM silver.order_payments
WHERE payment_value < 0;
