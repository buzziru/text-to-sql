SELECT table_name
FROM duckdb_tables()
WHERE database_name = current_database()
    AND schema_name = 'silver'
    AND table_name <> 'geolocation'
    AND NOT has_primary_key;
