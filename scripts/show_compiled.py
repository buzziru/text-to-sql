"""평가셋 문항의 정답 IR, 정답 SQL, 컴파일한 SQL과 두 결과를 나란히 보인다.

사용법: uv run python scripts/show_compiled.py <문항 id> ...
"""

import json
import sys

import duckdb

from text_to_sql.aggregate import DIALECT
from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH, PROJECT_ROOT
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology

EVAL = PROJECT_ROOT / "eval"
SHOWN_ROWS = 6


def main(ids: list[str]) -> None:
    ontology = load_ontology()
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        for path in sorted(EVAL.glob("*.jsonl")):
            for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
                if row["id"] not in ids:
                    continue
                for raw, sql in zip(row["ir"], row["sql"], strict=True):
                    result = compile_ir(IR.model_validate(raw), ontology)
                    compiled = result.sql()
                    print(f"== {row['id']} {json.dumps(raw, ensure_ascii=False)}")
                    print(f"-- 정답 SQL\n{sql}\n-- 컴파일한 SQL\n{compiled}")
                    print("정답:", con.sql(sql).fetchall()[:SHOWN_ROWS])
                    print("컴파일:", result.shown(con.sql(compiled).fetchall())[1][:SHOWN_ROWS])
                    print("기준:", ", ".join(result.basis))
                    print("조건:", " / ".join(result.conditions))
                    for empty in result.without_values:
                        count = con.sql(empty.query.sql(dialect=DIALECT)).fetchall()
                        period = "비교 기간" if empty.change else "지금 기간"
                        print(f"{empty.column}, {empty.name}, {period}: {empty.label}({empty.per}):", count)


if __name__ == "__main__":
    main(sys.argv[1:])
