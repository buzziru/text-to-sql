"""정답 IR과 질문 점검의 IR을 컴파일해 결과와 조인 수를 저장하거나, 저장한 것과 비교한다.

    uv run python scripts/compiled_snapshot.py save <파일>
    uv run python scripts/compiled_snapshot.py compare <파일>

원천이나 컴파일러를 바꾸기 전에 저장하고, 바꾼 뒤에 비교한다. 온톨로지로 검증을 통과하는
IR만 실행하고, 행의 순서는 보지 않는다. 조인은 DB 테이블을 읽는 것만 센다.
"""

import json
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, TypedDict

import duckdb
from sqlglot import exp

from text_to_sql.compiler import compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import Problems, validate

ROOT = Path(__file__).resolve().parents[1]
PROCESSES = 4


class Taken(TypedDict):
    joins: int
    rows: list[str]


type Snapshot = dict[str, Taken]


def irs() -> Iterator[tuple[str, dict[str, Any]]]:
    for path in sorted([*(ROOT / "eval").glob("*.jsonl"), *(ROOT / "docs/question_checks").glob("*/judgements.jsonl")]):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            raws = row.get("ir") or []
            for n, raw in enumerate(raws if isinstance(raws, list) else [raws]):
                yield f"{path.parent.name}/{path.stem}/{row['id']}/{n}", raw


def take(part: list[tuple[str, dict[str, Any]]]) -> Snapshot:
    ontology = load_ontology()
    taken: Snapshot = {}
    with duckdb.connect(str(DB_PATH), read_only=True, config={"threads": 2}) as con:
        for name, raw in part:
            ir = IR.model_validate(raw)
            if validate(ir, ontology) != Problems(missing=[], rejected=[]):
                continue
            compiled = compile_ir(ir, ontology)
            joins = [j for j in compiled.query.find_all(exp.Join) if isinstance(j.this, exp.Table) and j.this.db]
            rows = con.execute(compiled.sql()).fetchall()
            taken[name] = {"joins": len(joins), "rows": sorted(map(_shown, rows))}
    return taken


def _shown(row: tuple[object, ...]) -> str:
    """실수는 더하는 순서에 따라 끝자리가 달라져 유효숫자 9자리까지만 적는다."""
    return repr([f"{value:.9g}" if isinstance(value, float) else value for value in row])


def snapshot() -> Snapshot:
    items = list(irs())
    with ProcessPoolExecutor(PROCESSES) as pool:
        parts = pool.map(take, [items[n::PROCESSES] for n in range(PROCESSES)])
        return {name: item for part in parts for name, item in part.items()}


def compare(before: Snapshot, after: Snapshot) -> int:
    both = sorted(before.keys() & after.keys())
    different = sorted({*(before.keys() ^ after.keys()), *(n for n in both if before[n]["rows"] != after[n]["rows"])})
    print(f"IR {len(after)}개, 조인 {_joins(before)} → {_joins(after)}, 결과가 다른 것 {different}")
    for name in both:
        if before[name]["joins"] != after[name]["joins"]:
            print(f"  {name}: 조인 {before[name]['joins']} → {after[name]['joins']}")
    return 1 if different else 0


def main(action: str, file: Path) -> int:
    after = snapshot()
    if action == "compare":
        return compare(json.loads(file.read_text(encoding="utf-8")), after)
    file.write_text(json.dumps(after, ensure_ascii=False), encoding="utf-8")
    print(f"IR {len(after)}개 저장, 조인 {_joins(after)}")
    return 0


def _joins(taken: Snapshot) -> int:
    return sum(item["joins"] for item in taken.values())


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("save", "compare"):
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], Path(sys.argv[2])))
