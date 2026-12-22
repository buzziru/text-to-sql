CREATE OR REPLACE TABLE silver.customers AS
SELECT
    c.customer_id,
    c.customer_unique_id,
    c.customer_zip_code_prefix,
    c.customer_state,
    COALESCE(cr.canonical_city, silver.normalize_city(c.customer_city)) AS customer_city
FROM bronze.customers c
LEFT JOIN silver.city_corrections cr
    ON c.customer_state = cr.state
    AND c.customer_zip_code_prefix = cr.zip_code_prefix
    AND silver.normalize_city(c.customer_city) = cr.original_city
    AND cr.validation_status = 'verified';

ALTER TABLE silver.customers ADD PRIMARY KEY (customer_id);
