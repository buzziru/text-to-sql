CREATE OR REPLACE TABLE silver.geolocation AS
WITH normalized AS (
    SELECT
        geolocation_zip_code_prefix,
        geolocation_lat,
        geolocation_lng,
        geolocation_city,
        geolocation_state,
        LOWER(
            REGEXP_REPLACE(
                REGEXP_REPLACE(
                    strip_accents(TRIM(geolocation_city)),
                    '[''’]',
                    '',
                    'g'
                ),
                '[-\s]+',
                ' ',
                'g'
            )
        ) AS normalized_city
    FROM bronze.geolocation
)
SELECT
    n.*,
    COALESCE(cr.canonical_city, n.normalized_city) AS canonical_city
FROM normalized n
LEFT JOIN silver.city_corrections cr
    ON n.geolocation_state = cr.state
    AND n.geolocation_zip_code_prefix = cr.zip_code_prefix
    AND n.normalized_city = cr.original_city
    AND cr.validation_status = 'verified';
