CREATE OR REPLACE TABLE gold.dim_customers AS
WITH params AS (
    SELECT DATE '2018-09-01' AS as_of_date
),

first_purchases AS (
    SELECT
        customer_unique_id,
        BOOL_OR(CAST(delivered_at AS DATE) > estimated_delivery_date)
            AS first_purchase_late,
        AVG(review_score) AS first_purchase_review_score
    FROM gold.fact_orders
    WHERE purchase_number = 1
    GROUP BY customer_unique_id
),

customers AS (
    SELECT
        customer_unique_id,
        MIN(purchased_at) FILTER (WHERE order_status = 'delivered')
            AS first_purchase_at,
        MAX(purchased_at) FILTER (WHERE order_status = 'delivered')
            AS last_purchase_at,
        COUNT(DISTINCT CAST(purchased_at AS DATE))
            FILTER (WHERE order_status = 'delivered')
            AS purchase_date_count
    FROM gold.fact_orders
    GROUP BY customer_unique_id
),

second_purchases AS (
    SELECT
        customer_unique_id,
        MIN(purchased_at) AS second_purchase_at
    FROM gold.fact_orders
    WHERE purchase_number = 2
    GROUP BY customer_unique_id
)

SELECT
    c.*,
    DATE_DIFF('day', c.last_purchase_at::DATE, p.as_of_date) AS recency_days,
    s.second_purchase_at,
    f.first_purchase_late,
    f.first_purchase_review_score
FROM customers c

CROSS JOIN params p

LEFT JOIN second_purchases s
    ON c.customer_unique_id = s.customer_unique_id

LEFT JOIN first_purchases f
    ON c.customer_unique_id = f.customer_unique_id;

ALTER TABLE gold.dim_customers
ADD PRIMARY KEY (customer_unique_id);
