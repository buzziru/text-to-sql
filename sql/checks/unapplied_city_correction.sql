SELECT cr.*
FROM silver.city_corrections cr
ANTI JOIN silver.geolocation g
    ON g.geolocation_state = cr.state
    AND g.geolocation_zip_code_prefix = cr.zip_code_prefix
    AND g.normalized_city = cr.original_city
WHERE cr.validation_status = 'verified';
