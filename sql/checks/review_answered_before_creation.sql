SELECT review_id, order_id
FROM silver.order_reviews
WHERE review_answered_at < review_created_date;
