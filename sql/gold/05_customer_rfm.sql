CREATE OR REPLACE TABLE gold.customer_rfm AS
WITH params AS (
    SELECT
        DATE '2017-01-01' AS start_date,
        DATE '2018-09-01' AS as_of_date
),

amounts AS (
    SELECT
        customer_unique_id,
        SUM(product_amount) AS product_amount
    FROM gold.fact_orders
    WHERE order_status = 'delivered'
    GROUP BY customer_unique_id
),

rfm AS (
    SELECT
        d.customer_unique_id,
        DATE_DIFF('day', d.last_purchase_at::DATE, p.as_of_date) AS recency_days,
        d.purchase_date_count,
        a.product_amount / d.purchase_date_count AS monetary
    FROM gold.dim_customers d

    INNER JOIN amounts a
        ON d.customer_unique_id = a.customer_unique_id

    CROSS JOIN params p

    WHERE d.first_purchase_at >= p.start_date
),

scores AS (
    SELECT
        *,
        CASE
            WHEN recency_days <= 60 THEN 3
            WHEN recency_days <= 365 THEN 2
            ELSE 1
        END AS r_score,
        CASE
            WHEN purchase_date_count >= 2 THEN 2
            ELSE 1
        END AS f_score,
        CASE
            WHEN monetary >= 270 THEN 3
            WHEN monetary > 69 THEN 2
            ELSE 1
        END AS m_score
    FROM rfm
)

SELECT
    customer_unique_id,
    recency_days,
    monetary,
    r_score,
    f_score,
    m_score,
    CASE
        WHEN r_score = 3 AND f_score = 1 THEN '신규'
        WHEN r_score = 2 AND f_score = 1 AND m_score = 3 THEN '고액'
        WHEN r_score >= 2 AND f_score = 2 AND m_score >= 2 THEN '핵심'
        WHEN r_score = 1 THEN '이탈'
        WHEN r_score >= 2 AND f_score = 2 AND m_score = 1 THEN '소액 재구매'
        ELSE '일반'
    END AS segment
FROM scores;

ALTER TABLE gold.customer_rfm
ADD PRIMARY KEY (customer_unique_id);