CREATE OR REPLACE TABLE silver.sellers AS
SELECT *
FROM bronze.sellers;

ALTER TABLE silver.sellers ADD PRIMARY KEY (seller_id);
