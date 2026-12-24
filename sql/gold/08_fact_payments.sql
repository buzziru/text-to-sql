CREATE OR REPLACE TABLE gold.fact_payments AS
SELECT
    p.order_id,
    p.payment_sequential,
    o.order_status,
    o.purchased_at,
    o.customer_id,
    o.customer_unique_id,
    o.customer_state,
    p.payment_type,
    p.payment_installments,
    p.payment_value
FROM silver.order_payments p

INNER JOIN gold.fact_orders o
    ON p.order_id = o.order_id;

ALTER TABLE gold.fact_payments
ADD PRIMARY KEY (order_id, payment_sequential);
