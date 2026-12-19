CREATE OR REPLACE TABLE gold.dim_customers AS

SELECT 
    customer_unique_id,
    MIN(order_purchase_timestamp) AS first_purchase_at,
    DATE_TRUNC('month', MIN(order_purchase_timestamp))::DATE AS first_purchase_month,
    MAX(order_purchase_timestamp) AS last_purchase_at,
    COUNT(DISTINCT CAST(order_purchase_timestamp AS DATE)) AS purchase_date_count,
    COUNT(DISTINCT order_id) AS order_count,
    COUNT(DISTINCT order_purchase_timestamp::DATE) AS day_count,
    SUM(product_amount) AS product_amount_sum,
    SUM(order_total_amount) AS order_total_amount_sum
FROM gold.fact_orders
GROUP BY customer_unique_id;

ALTER TABLE gold.dim_customers
ADD PRIMARY KEY (customer_unique_id);
