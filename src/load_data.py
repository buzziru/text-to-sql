from pathlib import Path
import duckdb


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
DB_PATH = PROJECT_ROOT / "data" / "database.duckdb"


def load_data() -> None:
    if not RAW_DIR.exists():
        raise FileNotFoundError(f"Raw data directory not found: {RAW_DIR}")

    csv_files = sorted(RAW_DIR.glob("*.csv"))

    if not csv_files:
        raise FileNotFoundError(f"No CSV files found in {RAW_DIR}")

    con = duckdb.connect(str(DB_PATH))
    for schema in ["bronze", "silver", "gold"]:
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    try:
        for csv_file in csv_files:
            table_name = csv_file.stem.lower()
            table_name = table_name.replace("olist_", "").replace("_dataset", "")

            con.execute(f"DROP TABLE IF EXISTS bronze.{table_name}")
            relation = con.read_csv(str(csv_file), header=True, auto_detect=True)
            relation.create(f"bronze.{table_name}")

            row_count = con.execute(
                f"SELECT COUNT(*) FROM bronze.{table_name}"
                ).fetchone()[0]

            print(f"{table_name} : Loaded {row_count:,} rows")
    finally:
        con.close()
    
    print(f"\nDatabase created: {DB_PATH}")


if __name__ == "__main__":
    load_data()