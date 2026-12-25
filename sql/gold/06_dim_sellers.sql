CREATE OR REPLACE TABLE gold.dim_sellers AS
WITH params AS (
    SELECT DATE '2017-01-01' AS start_date
),

seller_items AS (
    SELECT
        i.seller_id,
        p.start_date,
        DATE_TRUNC('month', f.purchased_at)::DATE AS order_month
    FROM gold.fact_orders f

    INNER JOIN silver.order_items i
        ON f.order_id = i.order_id

    CROSS JOIN params p

    WHERE f.order_status = 'delivered'
        AND f.purchased_at >= p.start_date
),

streaks AS (
    SELECT
        seller_id,
        COUNT(*) AS month_count
    FROM (
        SELECT DISTINCT
            seller_id,
            order_month,
            DATE_DIFF('month', start_date, order_month)
                - DENSE_RANK() OVER (PARTITION BY seller_id ORDER BY order_month) AS streak_id
        FROM seller_items
    )
    GROUP BY seller_id, streak_id
),

first_sales AS (
    SELECT
        seller_id,
        MIN(purchased_at) AS first_sale_at
    FROM gold.fact_order_items
    WHERE order_status = 'delivered'
    GROUP BY seller_id
)

SELECT
    s.seller_id,
    s.seller_city,
    s.seller_state,
    f.first_sale_at,
    MAX(k.month_count) AS longest_streak_month_count
FROM silver.sellers s

LEFT JOIN streaks k
    ON s.seller_id = k.seller_id

LEFT JOIN first_sales f
    ON s.seller_id = f.seller_id

GROUP BY
    s.seller_id,
    s.seller_city,
    s.seller_state,
    f.first_sale_at;

ALTER TABLE gold.dim_sellers
ADD PRIMARY KEY (seller_id);
