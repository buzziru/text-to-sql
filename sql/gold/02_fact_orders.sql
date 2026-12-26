CREATE OR REPLACE TABLE gold.fact_orders AS
WITH order_amounts AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_status,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.purchased_at,
        o.approved_at,
        o.handed_to_carrier_at,
        o.delivered_at,
        o.estimated_delivery_date,
        SUM(oi.price) AS product_amount,
        SUM(oi.freight_value) AS freight_amount,
        SUM(oi.price) + SUM(oi.freight_value) AS order_total_amount
    FROM silver.orders o

    LEFT JOIN silver.order_items oi
        ON o.order_id = oi.order_id

    LEFT JOIN silver.customers c
        ON o.customer_id = c.customer_id

    GROUP BY
        o.order_id,
        o.customer_id,
        o.order_status,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.purchased_at,
        o.approved_at,
        o.handed_to_carrier_at,
        o.delivered_at,
        o.estimated_delivery_date
),

reviews AS (
    SELECT
        order_id,
        AVG(review_score) AS review_score
    FROM silver.order_reviews
    GROUP BY order_id
)

SELECT
    a.*,
    r.review_score,
    CASE
        WHEN a.order_status = 'delivered'
        THEN DENSE_RANK() OVER (
            PARTITION BY a.customer_unique_id, a.order_status
            ORDER BY CAST(a.purchased_at AS DATE)
        )
    END AS purchase_number
FROM order_amounts a

LEFT JOIN reviews r
    ON a.order_id = r.order_id;
