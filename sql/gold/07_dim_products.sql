CREATE OR REPLACE TABLE gold.dim_products AS
SELECT
    p.product_id,
    t.product_category_name_english,
    p.product_photos_qty,
    p.product_weight_g
FROM silver.products p

LEFT JOIN silver.product_category_name_translation_all t
    ON p.product_category_name = t.product_category_name;

ALTER TABLE gold.dim_products
ADD PRIMARY KEY (product_id);
