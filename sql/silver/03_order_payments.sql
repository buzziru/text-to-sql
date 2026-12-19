CREATE OR REPLACE TABLE silver.order_payments AS
SELECT
    order_id,
    CAST(payment_sequential AS TINYINT) AS payment_sequential,
    payment_type,
    payment_installments,
    CAST(payment_value AS DECIMAL(12, 2)) AS payment_value
FROM bronze.order_payments;

ALTER TABLE silver.order_payments ADD PRIMARY KEY (order_id, payment_sequential);
