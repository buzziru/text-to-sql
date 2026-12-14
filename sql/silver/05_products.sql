CREATE OR REPLACE TABLE silver.products AS
SELECT *
FROM bronze.products;

ALTER TABLE silver.products ADD PRIMARY KEY (product_id);
