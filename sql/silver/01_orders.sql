CREATE OR REPLACE TABLE silver.orders AS
SELECT *
FROM bronze.orders;

ALTER TABLE silver.orders ADD PRIMARY KEY (order_id);
