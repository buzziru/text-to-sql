WITH cities AS (
    SELECT geolocation_state AS state, canonical_city AS city
    FROM silver.geolocation
    UNION
    SELECT customer_state, customer_city
    FROM silver.customers
    UNION
    SELECT seller_state, seller_city
    FROM silver.sellers
)
SELECT
    state,
    LIST(city ORDER BY city) AS names
FROM cities
GROUP BY state, REPLACE(city, ' ', '')
HAVING COUNT(*) > 1;
