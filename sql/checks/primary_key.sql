SELECT table_name
FROM duckdb_tables()
WHERE schema_name = 'silver'
    AND table_name NOT IN ('city_corrections', 'geolocation')
    AND NOT has_primary_key;
