CREATE OR REPLACE MACRO silver.normalize_city(city) AS
    LOWER(
        TRIM(
            REGEXP_REPLACE(
                REGEXP_REPLACE(strip_accents(city), '[''’´`]', '', 'g'),
                '[-\s]+',
                ' ',
                'g'
            )
        )
    );
