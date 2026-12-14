CREATE OR REPLACE TABLE silver.order_reviews AS
SELECT *
FROM bronze.order_reviews;

ALTER TABLE silver.order_reviews ADD PRIMARY KEY (review_id, order_id);
