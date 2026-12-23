from typing import Any, NamedTuple

import pytest
from check_irs import report

from text_to_sql.ontology import load_ontology

ONTOLOGY = load_ontology()
FITS = {"metrics": [{"id": "order_count"}]}
UNKNOWN = {"metrics": [{"id": "no_such_metric"}]}
MALFORMED = {"metrics": []}


class Row(NamedTuple):
    label: str
    row: dict[str, Any]
    problem: str | None


ROWS = [
    Row("적힘", {"status": "ok", "ir": FITS}, None),
    Row("적힘인데 형식이 틀림", {"status": "ok", "ir": MALFORMED}, "validation error"),
    Row("적힘인데 없는 id", {"status": "ok", "ir": UNKNOWN}, "metric:no_such_metric"),
    Row("적힘인데 IR이 없음", {"status": "ok"}, "IR이 없다"),
    Row("온톨로지 부족", {"status": "ontology", "ir": UNKNOWN}, None),
    Row("온톨로지 부족인데 모두 있음", {"status": "ontology", "ir": FITS}, "온톨로지에 없는 id가 없는데"),
    Row("온톨로지 부족인데 형식이 틀림", {"status": "ontology", "ir": MALFORMED}, "validation error"),
    Row("IR 부족", {"status": "ir", "shape": "짝", "tried": [{"ir": MALFORMED, "why": "거절"}]}, None),
    Row("IR 부족인데 시도가 없음", {"status": "ir", "shape": "짝"}, "tried"),
    Row("IR 부족인데 모양이 없음", {"status": "ir", "tried": [{"ir": MALFORMED, "why": "거절"}]}, "shape"),
    Row("IR 부족인데 까닭이 없음", {"status": "ir", "shape": "짝", "tried": [{"ir": MALFORMED}]}, "why"),
    Row("모르는 판정", {"status": "either"}, "모르는 판정"),
]


@pytest.mark.parametrize("case", ROWS, ids=lambda case: case.label)
def test_judgement_matches_what_the_checks_say(case: Row) -> None:
    lines = report({"A01"}, [{"id": "A01", **case.row}], ONTOLOGY)
    if case.problem is None:
        assert lines == []
    else:
        assert len(lines) == 1
        assert case.problem in lines[0]


def test_every_question_is_judged_once() -> None:
    row = {"id": "A01", "status": "ok", "ir": FITS}
    assert report({"A02"}, [row, row], ONTOLOGY) == ["A02: 판정이 없다", "A01: 질문에 없다", "A01: 판정이 2개다"]
