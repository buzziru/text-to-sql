CREATE OR REPLACE TABLE gold.fact_orders AS
WITH order_amounts AS (
    SELECT
        oi.order_id,
        o.customer_id,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.order_purchase_timestamp,
        o.order_delivered_customer_date,
        o.order_estimated_delivery_date,
        SUM(oi.price) AS product_amount,
        SUM(oi.freight_value) AS freight_amount,
        SUM(oi.price) + SUM(oi.freight_value) AS order_total_amount
    FROM silver.order_items oi

    LEFT JOIN silver.orders o
        ON oi.order_id = o.order_id

    LEFT JOIN silver.customers c
        ON o.customer_id = c.customer_id

    WHERE o.order_status = 'delivered'

    GROUP BY
        oi.order_id,
        o.customer_id,
        c.customer_unique_id,
        c.customer_state,
        c.customer_city,
        o.order_purchase_timestamp,
        o.order_delivered_customer_date,
        o.order_estimated_delivery_date
),

reviews AS (
    SELECT
        order_id,
        AVG(review_score) AS review_score
    FROM silver.order_reviews
    GROUP BY order_id
),

payments AS (
    SELECT
        order_id,
        BOOL_OR(payment_type = 'credit_card') AS uses_credit_card
    FROM silver.order_payments
    GROUP BY order_id
),

items AS (
    SELECT
        order_id,
        COUNT(DISTINCT seller_id) AS seller_count,
        AVG(distance_km) AS average_distance_km
    FROM gold.fact_order_items
    GROUP BY order_id
)

SELECT
    a.*,
    r.review_score,
    p.uses_credit_card,
    i.seller_count,
    i.average_distance_km
FROM order_amounts a

LEFT JOIN reviews r
    ON a.order_id = r.order_id

LEFT JOIN payments p
    ON a.order_id = p.order_id

LEFT JOIN items i
    ON a.order_id = i.order_id;
