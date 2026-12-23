CREATE OR REPLACE TABLE silver.orders AS
SELECT
    order_id,
    customer_id,
    order_status,
    order_purchase_timestamp AS purchased_at,
    order_approved_at AS approved_at,
    order_delivered_carrier_date AS handed_to_carrier_at,
    order_delivered_customer_date AS delivered_at,
    CAST(order_estimated_delivery_date AS DATE) AS estimated_delivery_date
FROM bronze.orders;

ALTER TABLE silver.orders ADD PRIMARY KEY (order_id);
