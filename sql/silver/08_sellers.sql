CREATE OR REPLACE TABLE silver.sellers AS
SELECT
    s.* REPLACE (
        COALESCE(cr.canonical_city, silver.normalize_city(s.seller_city)) AS seller_city
    )
FROM bronze.sellers s
LEFT JOIN silver.city_corrections cr
    ON s.seller_state = cr.state
    AND s.seller_zip_code_prefix = cr.zip_code_prefix
    AND silver.normalize_city(s.seller_city) = cr.original_city
    AND cr.validation_status = 'verified';

ALTER TABLE silver.sellers ADD PRIMARY KEY (seller_id);
