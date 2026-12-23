CREATE OR REPLACE TABLE gold.dim_customers AS
WITH first_orders AS (
    SELECT
        customer_unique_id,
        CAST(order_delivered_customer_date AS DATE) > CAST(order_estimated_delivery_date AS DATE)
            AS first_order_late,
        review_score AS first_order_review_score
    FROM gold.fact_orders
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY customer_unique_id
        ORDER BY order_purchase_timestamp, order_id
    ) = 1
),

customers AS (
    SELECT
        customer_unique_id,
        MIN(order_purchase_timestamp) AS first_purchase_at,
        DATE_TRUNC('month', MIN(order_purchase_timestamp))::DATE AS first_purchase_month,
        MAX(order_purchase_timestamp) AS last_purchase_at,
        COUNT(DISTINCT CAST(order_purchase_timestamp AS DATE)) AS purchase_date_count,
        COUNT(DISTINCT order_id) AS order_count,
        SUM(product_amount) AS product_amount_sum,
        SUM(order_total_amount) AS order_total_amount_sum
    FROM gold.fact_orders
    GROUP BY customer_unique_id
),

second_purchases AS (
    SELECT
        f.customer_unique_id,
        MIN(f.order_purchase_timestamp) AS second_purchase_at
    FROM gold.fact_orders f

    INNER JOIN customers c
        ON f.customer_unique_id = c.customer_unique_id

    WHERE CAST(f.order_purchase_timestamp AS DATE) > CAST(c.first_purchase_at AS DATE)
    GROUP BY f.customer_unique_id
)

SELECT
    c.*,
    s.second_purchase_at,
    f.first_order_late,
    f.first_order_review_score
FROM customers c

LEFT JOIN second_purchases s
    ON c.customer_unique_id = s.customer_unique_id

LEFT JOIN first_orders f
    ON c.customer_unique_id = f.customer_unique_id;

ALTER TABLE gold.dim_customers
ADD PRIMARY KEY (customer_unique_id);
