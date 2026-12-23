CREATE OR REPLACE TABLE gold.dim_sellers AS
WITH params AS (
    SELECT DATE '2017-01-01' AS start_date
),

seller_items AS (
    SELECT
        i.seller_id,
        i.price,
        p.start_date,
        DATE_TRUNC('month', f.order_purchase_timestamp)::DATE AS order_month
    FROM gold.fact_orders f

    INNER JOIN silver.order_items i
        ON f.order_id = i.order_id

    CROSS JOIN params p

    WHERE f.order_purchase_timestamp >= p.start_date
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

sellers AS (
    SELECT
        seller_id,
        SUM(price) AS product_amount
    FROM seller_items
    GROUP BY seller_id
)

SELECT
    s.seller_id,
    s.product_amount,
    NTILE(10) OVER (ORDER BY s.product_amount DESC, s.seller_id) AS revenue_decile,
    MAX(t.month_count) AS longest_streak_month_count
FROM sellers s

INNER JOIN streaks t
    ON s.seller_id = t.seller_id

GROUP BY s.seller_id, s.product_amount;

ALTER TABLE gold.dim_sellers
ADD PRIMARY KEY (seller_id);
