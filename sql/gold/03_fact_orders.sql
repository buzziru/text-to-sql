CREATE OR REPLACE TABLE gold.fact_orders AS
WITH order_amounts AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.order_status,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.order_purchase_timestamp AS purchased_at,
        o.order_approved_at AS approved_at,
        o.order_delivered_carrier_date AS handed_to_carrier_at,
        o.order_delivered_customer_date AS delivered_at,
        CAST(o.order_estimated_delivery_date AS DATE) AS estimated_delivery_date,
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
        o.order_purchase_timestamp,
        o.order_approved_at,
        o.order_delivered_carrier_date,
        o.order_delivered_customer_date,
        o.order_estimated_delivery_date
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
    r.review_score
FROM order_amounts a

LEFT JOIN reviews r
    ON a.order_id = r.order_id;
