SELECT DISTINCT product_category_name
FROM silver.products
ANTI JOIN silver.product_category_name_translation_all USING (product_category_name)
WHERE product_category_name IS NOT NULL;
