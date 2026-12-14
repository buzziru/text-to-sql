CREATE OR REPLACE TABLE silver.city_corrections (
    state VARCHAR,
    zip_code_prefix VARCHAR,
    original_city VARCHAR,
    canonical_city VARCHAR,
    validation_status VARCHAR,
    correction_reason VARCHAR,
    PRIMARY KEY (state, zip_code_prefix, original_city)
);

INSERT INTO silver.city_corrections VALUES
    ('SP', '07097', 'adamantina', 'guarulhos', 'verified', 'ZIP coordinates and customer records match Guarulhos'),
    ('SP', '19870', 'florinia', 'florinea', 'verified', 'probable misspelling; official municipality name is Florínea'),
    ('SP', '18271', 'sao paulo', 'tatui', 'verified', 'ZIP coordinates and customer records match tatui');
