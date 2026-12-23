"""DB의 컬럼마다 이름이 나오는 온톨로지, SQL, 평가셋, 테스트, 노트북을 보인다.

uv run --no-sync python scripts/column_usage.py [스키마 ...]   # 기본은 gold

테이블 이름과 컬럼 이름이 한 파일(평가셋은 한 문항)에 함께 나오는지만 본다. 테이블을 만드는 SQL도 나온다.
"""

import json
import re
import sys
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent


def texts(root: Path) -> dict[str, dict[str, str]]:
    def read(pattern: str) -> dict[str, str]:
        return {
            path.relative_to(root).with_suffix("").as_posix(): path.read_text(encoding="utf-8")
            for path in sorted(root.glob(pattern))
        }

    return {
        "온톨로지": read("ontology/**/*.yaml"),
        "SQL": read("sql/**/*.sql"),
        "평가셋": {
            json.loads(line)["id"]: line
            for path in sorted(root.glob("eval/*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()
        },
        "테스트": read("tests/*.py"),
        "노트북": read("notebooks/**/*.ipynb"),
    }


def places(table: str, column: str, sources: dict[str, dict[str, str]]) -> dict[str, list[str]]:
    names = [re.compile(rf"\b{re.escape(name)}\b") for name in (table, column)]
    found = {kind: [key for key, text in files.items() if all(name.search(text) for name in names)]
             for kind, files in sources.items()}
    return {kind: keys for kind, keys in found.items() if keys}


if __name__ == "__main__":
    schemas = sys.argv[1:] or ["gold"]
    with duckdb.connect(ROOT / "data" / "database.duckdb", read_only=True) as con:
        columns = con.execute(
            "select table_schema, table_name, column_name from information_schema.columns "
            "where list_contains(?, table_schema) order by table_schema, table_name, ordinal_position",
            [schemas],
        ).fetchall()
    sources = texts(ROOT)
    for schema, table, column in columns:
        used = places(table, column, sources)
        shown = ", ".join(f"{kind} {len(keys)}({' '.join(keys[:3])})" for kind, keys in used.items())
        print(f"{schema}.{table}.{column} | {shown or '없음'}")
