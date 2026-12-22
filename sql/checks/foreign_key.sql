SELECT 'orders.customer_id' AS foreign_key, customer_id AS missing_value
FROM silver.orders
ANTI JOIN silver.customers USING (customer_id)

UNION ALL

SELECT 'order_items.order_id' AS foreign_key, order_id AS missing_value
FROM silver.order_items
ANTI JOIN silver.orders USING (order_id)

UNION ALL

SELECT 'order_items.product_id' AS foreign_key, product_id AS missing_value
FROM silver.order_items
ANTI JOIN silver.products USING (product_id)

UNION ALL

SELECT 'order_items.seller_id' AS foreign_key, seller_id AS missing_value
FROM silver.order_items
ANTI JOIN silver.sellers USING (seller_id)

UNION ALL

SELECT 'order_payments.order_id' AS foreign_key, order_id AS missing_value
FROM silver.order_payments
ANTI JOIN silver.orders USING (order_id)

UNION ALL

SELECT 'order_reviews.order_id' AS foreign_key, order_id AS missing_value
FROM silver.order_reviews
ANTI JOIN silver.orders USING (order_id)

UNION ALL

SELECT 'customers.customer_zip_code_prefix' AS foreign_key, customer_zip_code_prefix AS missing_value
FROM silver.customers
ANTI JOIN gold.dim_locations ON zip_code_prefix = customer_zip_code_prefix

UNION ALL

SELECT 'sellers.seller_zip_code_prefix' AS foreign_key, seller_zip_code_prefix AS missing_value
FROM silver.sellers
ANTI JOIN gold.dim_locations ON zip_code_prefix = seller_zip_code_prefix;
