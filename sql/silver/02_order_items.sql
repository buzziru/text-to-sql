CREATE OR REPLACE TABLE silver.order_items AS
SELECT
    order_id,
    CAST(order_item_id AS TINYINT) AS order_item_id,
    product_id,
    seller_id,
    shipping_limit_date AS shipping_limit_at,
    CAST(price AS DECIMAL(12, 2)) AS price,
    CAST(freight_value AS DECIMAL(12, 2)) AS freight_value
FROM bronze.order_items;

ALTER TABLE silver.order_items ADD PRIMARY KEY (order_id, order_item_id);
