from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple

import pytest

from text_to_sql.compare import Row, same_result

EXPECTED: list[Row] = [("SP", 10, 2.5), ("RJ", 7, None), ("MG", 7, 1.0)]


class Case(NamedTuple):
    name: str
    actual: list[Row]
    same: bool


CASES = [
    Case("같은 결과", [("SP", 10, 2.5), ("RJ", 7, None), ("MG", 7, 1.0)], True),
    Case("수치 타입만 다름", [("SP", Decimal(10), 2.5), ("RJ", 7.0, None), ("MG", 7, Decimal("1.0"))], True),
    Case("동점인 행의 순서만 다름", [("SP", 10, 2.5), ("MG", 7, 1.0), ("RJ", 7, None)], True),
    Case("값 하나가 다름", [("SP", 10, 2.5), ("RJ", 7, None), ("MG", 7, 1.1)], False),
    Case("NULL 자리에 0", [("SP", 10, 2.5), ("RJ", 7, 0), ("MG", 7, 1.0)], False),
    Case("행 하나가 빠짐", [("SP", 10, 2.5), ("RJ", 7, None)], False),
    Case("차원값이 다름", [("SP", 10, 2.5), ("RJ", 7, None), ("BA", 7, 1.0)], False),
    Case("같은 차원값이 두 번", [("SP", 10, 2.5), ("SP", 7, None), ("MG", 7, 1.0)], False),
    Case("지표 열의 순서가 바뀜", [("SP", 2.5, 10), ("RJ", None, 7), ("MG", 1.0, 7)], False),
    Case("정렬 방향이 반대", [("MG", 7, 1.0), ("RJ", 7, None), ("SP", 10, 2.5)], False),
]


@pytest.mark.parametrize("case", CASES, ids=[case.name for case in CASES])
def test_same_result(case: Case) -> None:
    assert same_result(EXPECTED, case.actual, keys=1, sort_columns=[1]) is case.same


def test_row_order_is_ignored_without_sort_columns() -> None:
    assert same_result(EXPECTED, EXPECTED[::-1], keys=1)


def test_midnight_timestamp_equals_date() -> None:
    assert same_result([(date(2018, 1, 1), 3)], [(datetime(2018, 1, 1), 3)], keys=1)
    assert not same_result([(date(2018, 1, 1), 3)], [(datetime(2018, 1, 1, 9), 3)], keys=1)


def test_rows_without_dimensions_compare_by_value() -> None:
    assert same_result([(3, 1.5)], [(3, 1.5)], keys=0)
    assert not same_result([(3, 1.5)], [(4, 1.5)], keys=0)
