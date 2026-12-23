CREATE OR REPLACE TABLE gold.dim_locations AS
WITH records AS (
    SELECT
        1 AS priority,
        geolocation_zip_code_prefix AS zip_code_prefix,
        canonical_city AS city,
        geolocation_state AS state
    FROM silver.geolocation

    UNION ALL

    SELECT 2, customer_zip_code_prefix, customer_city, customer_state
    FROM silver.customers

    UNION ALL

    SELECT 3, seller_zip_code_prefix, seller_city, seller_state
    FROM silver.sellers
),

names AS (
    SELECT
        zip_code_prefix,
        city,
        state
    FROM records
    GROUP BY priority, zip_code_prefix, city, state
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY zip_code_prefix
        ORDER BY priority, COUNT(*) DESC, city, state
    ) = 1
),

coordinates AS (
    SELECT
        geolocation_zip_code_prefix AS zip_code_prefix,
        MEDIAN(geolocation_lat) AS latitude,
        MEDIAN(geolocation_lng) AS longitude
    FROM silver.geolocation
    -- 브라질 영토의 범위. 동쪽 끝은 섬인 fernando de noronha를 포함한다.
    WHERE geolocation_lat BETWEEN -33.8 AND 5.3
        AND geolocation_lng BETWEEN -74.0 AND -32.3
    GROUP BY geolocation_zip_code_prefix
)

SELECT
    n.zip_code_prefix,
    n.city,
    n.state,
    c.latitude,
    c.longitude
FROM names n

LEFT JOIN coordinates c
    ON n.zip_code_prefix = c.zip_code_prefix;

ALTER TABLE gold.dim_locations
ADD PRIMARY KEY (zip_code_prefix);
