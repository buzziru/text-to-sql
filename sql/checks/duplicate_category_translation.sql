SELECT product_category_name
FROM silver.product_category_name_translation_all
GROUP BY product_category_name
HAVING COUNT(*) > 1;
