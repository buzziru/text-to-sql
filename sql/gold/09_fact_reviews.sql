CREATE OR REPLACE TABLE gold.fact_reviews AS
SELECT
    r.review_id,
    r.order_id,
    o.order_status,
    o.purchased_at,
    o.customer_id,
    o.customer_unique_id,
    o.customer_state,
    r.review_score,
    r.review_created_date,
    r.review_answered_at
FROM silver.order_reviews r

INNER JOIN gold.fact_orders o
    ON r.order_id = o.order_id;

ALTER TABLE gold.fact_reviews
ADD PRIMARY KEY (review_id, order_id);
