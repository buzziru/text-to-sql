CREATE OR REPLACE TABLE silver.order_reviews AS
SELECT
    review_id,
    order_id,
    CAST(review_score AS INTEGER) AS review_score,
    review_comment_title,
    review_comment_message,
    review_creation_date AS review_created_at,
    review_answer_timestamp AS review_answered_at
FROM bronze.order_reviews;

ALTER TABLE silver.order_reviews ADD PRIMARY KEY (review_id, order_id);
