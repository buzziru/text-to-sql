from datetime import date, datetime
from decimal import Decimal
from typing import NamedTuple

import pytest

from text_to_sql.compare import Row, same_answer, same_result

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


BY_STATE: list[Row] = [("SP", 3, 0.5), ("RJ", 1, 0.25)]


class Reply(NamedTuple):
    label: str
    rows: list[Row]
    right: bool


REPLIES = [
    Reply("행 순서만 다름", [("RJ", 1, 0.25), ("SP", 3, 0.5)], True),
    Reply("열 순서만 다름", [(0.5, "SP", 3), (0.25, "RJ", 1)], True),
    Reply("열이 더 붙음", [("SP", "상파울루", 3, 0.5), ("RJ", "리우", 1, 0.25)], True),
    Reply("지표가 빠짐", [("SP", 3), ("RJ", 1)], False),
    Reply("값이 다른 행에 붙음", [("SP", 1, 0.5), ("RJ", 3, 0.25)], False),
    Reply("행이 빠짐", [("SP", 3, 0.5)], False),
]


@pytest.mark.parametrize("reply", REPLIES, ids=lambda reply: reply.label)
def test_answer_columns_are_matched_by_value(reply: Reply) -> None:
    assert same_answer(BY_STATE, reply.rows, 1) == reply.right


def test_answer_order_counts_only_when_asked() -> None:
    assert same_answer(BY_STATE, BY_STATE[::-1], 1)
    assert not same_answer(BY_STATE, BY_STATE[::-1], 1, [1])
    tied: list[Row] = [("SP", 3), ("RJ", 2), ("MG", 2)]
    assert same_answer(tied, [("SP", 3), ("MG", 2), ("RJ", 2)], 1, [1])


def test_answers_without_rows_are_the_same() -> None:
    assert same_answer([], [], 1)
    assert not same_answer([], [("SP", 1)], 1)


def test_step_name_and_an_equal_measure_are_both_used() -> None:
    assert same_answer([(1, 1), (2, 2)], [("1→2", 1), ("2→3", 2)], 1)


def test_columns_with_the_same_values_are_matched_quickly() -> None:
    size = 30
    table: list[Row] = [(f"r{i}", *(int(i == j) for j in range(size))) for i in range(size)]
    turned: list[Row] = [(row[0], *row[:0:-1]) for row in table]
    assert same_answer(table, turned, 1)
    moved: list[Row] = [(*row, i) for i, row in enumerate(table)]
    assert not same_answer(moved, [(*row, (i * 7 + (i > 9)) % size) for i, row in enumerate(table)], 1, unnamed=[0])
    assert not same_answer(moved, [(*row, size) for row in table], 1, unnamed=[0])
    zeros: list[Row] = [(f"r{i}", *[0] * size) for i in range(3)]
    assert not same_answer(zeros, [(*row[:-1], 1) for row in zeros], 1)


def test_dimension_with_one_value_can_be_left_out() -> None:
    assert same_answer([(True, 0.65)], [(0.65,)], 1)
    assert same_answer([("SP", "a", 1), ("SP", "b", 2)], [("a", 1), ("b", 2)], 2)
    assert not same_answer([("2017-11", 5)], [(5,)], 1)
    assert not same_answer([("a", 1), ("b", 1)], [("a",), ("b",)], 1)


def test_decimal_median_drops_the_last_half() -> None:
    expected: list[Row] = [("a", 83.355), ("b", 74.9)]
    assert same_answer(expected, [("a", Decimal("83.35")), ("b", Decimal("74.90"))], 1)
    assert not same_answer(expected, [("a", Decimal("83.36")), ("b", Decimal("74.90"))], 1)
    assert not same_answer([("a", 83.357)], [("a", Decimal("83.35"))], 1)
    assert not same_answer(expected, [("a", 83.35), ("b", 74.9)], 1)
    assert not same_answer([("a", 2.5)], [("a", Decimal(2))], 1)


def test_two_equal_columns_need_two_columns() -> None:
    assert not same_answer([("a", 1, 1)], [("a", 1)], 1)


def test_unnamed_column_is_not_compared() -> None:
    expected: list[Row] = [("2 미만", 3), ("2 이상", 1)]
    assert same_answer(expected, [("1개", 3), ("2개 이상", 1)], 1, unnamed=[0])
    assert not same_answer(expected, [("1개", 1), ("2개 이상", 2)], 1, unnamed=[0])


def test_step_to_the_next_number_equals_its_start() -> None:
    expected: list[Row] = [(1, 0.02), (2, 0.07)]
    assert same_answer(expected, [("1→2", 0.02), ("2→3", 0.07)], 1)
    assert same_answer(expected, [("1차 → 2차", 0.02), ("2차 → 3차", 0.07)], 1)
    assert not same_answer(expected, [("1→2", 0.07), ("2→3", 0.02)], 1)
    assert not same_answer(expected, [("1→3", 0.02), ("2→4", 0.07)], 1)
    assert not same_answer(expected, [("1~2", 0.02), ("2~3", 0.07)], 1)
    assert not same_answer([("a", 1), ("b", 2)], [("a", "1→2"), ("b", "2→3")], 1)


def test_name_of_a_blank_equals_null() -> None:
    assert same_answer([("카테고리 없음", 3), ("a", 1)], [(None, 3), ("a", 1)], 1, blanks={"카테고리 없음"})
    assert not same_answer([("카테고리 없음", 3), ("a", 1)], [(None, 3), ("a", 1)], 1)


def test_answer_with_a_list_column_is_compared() -> None:
    assert same_answer([("a", 1)], [("a", 1, ["b", "c"])], 1, blanks={"합계"})
    assert not same_answer([("a", 1)], [(["a"], 1)], 1, blanks={"합계"})
