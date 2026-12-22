from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
DB_PATH = PROJECT_ROOT / "data" / "database.duckdb"
SQL_DIR = PROJECT_ROOT / "sql"
ONTOLOGY_DIR = PROJECT_ROOT / "ontology"
