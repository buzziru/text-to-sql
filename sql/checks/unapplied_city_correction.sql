WITH cities AS (
    SELECT
        geolocation_state AS state,
        geolocation_zip_code_prefix AS zip_code_prefix,
        geolocation_city AS city
    FROM bronze.geolocation
    UNION
    SELECT customer_state, customer_zip_code_prefix, customer_city
    FROM bronze.customers
    UNION
    SELECT seller_state, seller_zip_code_prefix, seller_city
    FROM bronze.sellers
)
SELECT cr.*
FROM silver.city_corrections cr
ANTI JOIN cities c
    ON c.state = cr.state
    AND c.zip_code_prefix = cr.zip_code_prefix
    AND silver.normalize_city(c.city) = cr.original_city
WHERE cr.validation_status = 'verified';
