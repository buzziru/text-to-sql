CREATE OR REPLACE TABLE silver.product_category_name_translation AS
SELECT *
FROM bronze.product_category_name_translation;

ALTER TABLE silver.product_category_name_translation ADD PRIMARY KEY (product_category_name);

CREATE OR REPLACE TABLE silver.product_category_name_translation_corrections (
    product_category_name VARCHAR PRIMARY KEY,
    product_category_name_english VARCHAR NOT NULL,
    source VARCHAR NOT NULL,
    note VARCHAR,
    created_at DATE
);

INSERT INTO silver.product_category_name_translation_corrections VALUES
    (
        'portateis_cozinha_e_preparadores_de_alimentos',
        'portable_kitchen_and_food_preparers',
        'manual',
        'Missing from original translation dataset',
        '2026-12-04'
    ),
    (
        'pc_gamer',
        'pc_gamer',
        'manual',
        'Missing from original translation dataset',
        '2026-12-04'
    );

CREATE OR REPLACE VIEW silver.product_category_name_translation_all AS
SELECT
    product_category_name,
    product_category_name_english,
    'original' AS source
FROM silver.product_category_name_translation

UNION ALL

SELECT
    product_category_name,
    product_category_name_english,
    source
FROM silver.product_category_name_translation_corrections;
