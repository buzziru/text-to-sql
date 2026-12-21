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
)

SELECT *
FROM order_amounts;
