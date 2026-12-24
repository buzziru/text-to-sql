"""질문 점검의 판정 파일에 적은 IR을 스키마와 온톨로지로 검사한다. 판정 형식은 question-check 스킬에 있다."""

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from text_to_sql.ir import IR
from text_to_sql.ontology import Ontology, load_ontology
from text_to_sql.validate import (
    ir_calc_problems,
    ir_order_problems,
    ir_params_problems,
    ir_per_problems,
    ir_value_problems,
    missing_ids,
)

STATUSES = {"ok", "ontology", "ir"}


def ir_problems(raw: dict[str, Any], ontology: Ontology) -> tuple[list[str], list[str]]:
    """IR이 거절되는 까닭과, 온톨로지에 없는 id를 낸다."""
    try:
        ir = IR.model_validate(raw)
    except ValidationError as error:
        return [str(error)], []
    if missing := sorted(f"{kind}:{name}" for kind, name in missing_ids([ir], ontology)):
        return [], missing
    checks = [ir_params_problems, ir_calc_problems, ir_order_problems, ir_per_problems, ir_value_problems]
    return [problem for check in checks for problem in check(ir, ontology)], []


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


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


if __name__ == "__main__":
    judged_rows = read_lines(Path(sys.argv[2]))
    problems = report({row["id"] for row in read_lines(Path(sys.argv[1]))}, judged_rows, load_ontology())
    print("\n".join([*problems, str(dict(Counter(row["status"] for row in judged_rows)))]))
    sys.exit(bool(problems))
