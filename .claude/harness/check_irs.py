"""질문 점검의 판정 파일에 적은 IR을 스키마와 온톨로지로 검사하고, 정답 SQL을 주면 실행 결과를 비교한다.

부르는 꼴은 `check_irs.py <questions.jsonl> <judgements.jsonl> [answers.jsonl]`이고, 파일의 형식은
extend-ontology-ir 스킬에 있다.
"""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import duckdb
from pydantic import ValidationError

from text_to_sql.compare import same_result
from text_to_sql.compiler import Compiled, compile_ir
from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.validate import validate

STATUSES = {"ok", "ontology", "ir"}
CAUSES = {"ir", "sql", "definition"}


def ir_problems(raw: dict[str, Any], ontology: Ontology) -> tuple[list[str], list[str]]:
    """IR이 거절되는 까닭과, 온톨로지에 없는 id를 낸다."""
    try:
        ir = IR.model_validate(raw)
    except ValidationError as error:
        return [str(error)], []
    problems = validate(ir, ontology)
    return problems.rejected, [f"{kind}:{name}" for kind, name in problems.missing]


def row_problems(row: dict[str, Any], ontology: Ontology) -> list[str]:
    status = row["status"]
    if status not in STATUSES:
        return [f"모르는 판정 {status}"]
    if status == "ir":
        tried = row.get("tried") or []
        return [
            *([] if row.get("shape") else ["막힌 모양의 이름(shape)이 없다"]),
            *([] if tried else ["다르게 적어 본 IR(tried)이 없다"]),
            *(f"tried {n}번에 ir이나 why가 없다" for n, t in enumerate(tried, 1) if not (t.get("ir") and t.get("why"))),
        ]
    if not row.get("ir"):
        return ["IR이 없다"]
    rejected, missing = ir_problems(row["ir"], ontology)
    if status == "ok":
        return [*rejected, *(f"온톨로지에 없다 {name}" for name in missing)]
    return rejected or ([] if missing else ["온톨로지에 없는 id가 없는데 온톨로지 부족으로 적었다"])


def report(questions: set[str], rows: list[dict[str, Any]], ontology: Ontology) -> list[str]:
    judged = Counter(row["id"] for row in rows)
    lines = [f"{row['id']}: {problem}" for row in rows for problem in row_problems(row, ontology)]
    lines += [f"{id_}: 판정이 없다" for id_ in sorted(questions - judged.keys())]
    lines += [f"{id_}: 질문에 없다" for id_ in sorted(judged.keys() - questions)]
    lines += [f"{id_}: 판정이 {n}개다" for id_, n in judged.items() if n > 1]
    return lines


def result_problems(
    row: dict[str, Any], sql: str | None, ontology: Ontology, con: duckdb.DuckDBPyConnection
) -> list[str]:
    """적힌 IR을 컴파일한 결과와 정답 SQL의 결과가 다르면 낸다.

    판정의 `columns`는 정답 SQL의 열에 차례로 맞출 IR의 열이고, 없으면 IR의 열을 모두 비교한다.
    `hidden`인 정렬 기준은 결과에 값이 없어 순서를 비교하지 않는다.
    """
    if sql is None:
        return ["정답 SQL이 없다"]
    difference = row.get("difference") or {}
    if difference and not (difference.get("cause") in CAUSES and difference.get("why")):
        return ["difference에 cause나 why가 없다"]
    ir = IR.model_validate(row["ir"])
    compiled = compile_ir(ir, ontology)
    if compiled.spread is not None:
        return _spread_problems(compiled, sql, [compiled.columns.index(order.by) for order in ir.order_by], con)
    names = row.get("columns") or compiled.columns
    if unknown := [name for name in names if name not in compiled.columns]:
        return [f"IR이 내지 않는 열 {unknown}. IR의 열은 {compiled.columns}"]
    places = [compiled.columns.index(name) for name in names]
    hidden = {metric.ref for metric in ir.metrics if metric.hidden}
    orders = [order.by for order in ir.order_by if order.by not in hidden]
    if left_out := [by for by in orders if by not in names]:
        return [f"정렬 기준 {left_out}이 columns에 없어 순서를 비교하지 못한다"]
    keys = sum(place < compiled.dimensions for place in places)
    if any(place >= compiled.dimensions for place in places[:keys]):
        return ["columns는 차원을 앞에 둔다"]
    try:
        expected = con.sql(sql).fetchall()
    except duckdb.Error as error:
        return [f"정답 SQL이 실행되지 않는다: {error}"]
    actual = [tuple(found[place] for place in places) for found in con.sql(compiled.sql()).fetchall()]
    if same_result(expected, actual, keys, [names.index(by) for by in orders]):
        return []
    return [f"결과가 다르다. 정답 SQL {len(expected)}행 {expected[:2]}, IR {len(actual)}행 {actual[:2]}"]


def _spread_problems(
    compiled: Compiled, sql: str, sort_columns: list[int], con: duckdb.DuckDBPyConnection
) -> list[str]:
    """열로 펼친 결과를 위치로 맞춰 비교한다."""
    expected = con.sql(sql).fetchall()
    _, actual = compiled.shown(con.sql(compiled.sql()).fetchall())
    keys = compiled.dimensions - 1
    place = compiled.spread.place if compiled.spread else 0
    if same_result(expected, actual, keys, [i - (i > place) for i in sort_columns]):
        return []
    return [f"결과가 다르다. 정답 SQL {len(expected)}행 {expected[:2]}, IR {len(actual)}행 {actual[:2]}"]


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


if __name__ == "__main__":
    judged_rows = read_lines(Path(sys.argv[2]))
    loaded = load_ontology()
    problems = report({row["id"] for row in read_lines(Path(sys.argv[1]))}, judged_rows, loaded)
    if not problems and len(sys.argv) > 3:
        answers = {row["id"]: row["sql"] for row in read_lines(Path(sys.argv[3]))}
        with duckdb.connect(str(DB_PATH), read_only=True) as db:
            problems = [
                f"{row['id']}: {problem}"
                for row in judged_rows if row["status"] == "ok"
                for problem in result_problems(row, answers.get(row["id"]), loaded, db)
            ]
    print("\n".join([*problems, str(dict(Counter(row["status"] for row in judged_rows)))]))
    sys.exit(bool(problems))
