CREATE OR REPLACE TABLE gold.dim_customers AS
WITH first_orders AS (
    SELECT
        customer_unique_id,
        CAST(delivered_at AS DATE) > estimated_delivery_date
            AS first_order_late,
        review_score AS first_order_review_score
    FROM gold.fact_orders
    WHERE order_status = 'delivered'
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY customer_unique_id
        ORDER BY purchased_at, order_id
    ) = 1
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
        f.customer_unique_id,
        MIN(f.purchased_at) AS second_purchase_at
    FROM gold.fact_orders f

    INNER JOIN customers c
        ON f.customer_unique_id = c.customer_unique_id

    WHERE f.order_status = 'delivered'
        AND CAST(f.purchased_at AS DATE) > CAST(c.first_purchase_at AS DATE)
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
