"""IR과 온톨로지가 함께 쓰는 값의 타입."""

from datetime import date
from enum import StrEnum
from typing import Annotated, TypeGuard

from pydantic import Field

Params = dict[str, Annotated[int, Field(strict=True)]]
Scalar = str | int | float | bool


def is_number(value: object) -> TypeGuard[int | float]:
    """참·거짓은 수로 보지 않는다."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class Op(StrEnum):
    EQ = "="
    NE = "!="
    GT = ">"
    GTE = ">="
    LT = "<"
    LTE = "<="
    BETWEEN = "between"
    IN = "in"
    NOT_IN = "not_in"
    IS_NULL = "is_null"
    IS_NOT_NULL = "is_not_null"

    @property
    def is_matching(self) -> bool:
        """값이 같은지 보는 연산인지 본다. 나머지는 크기를 견주거나 비었는지 본다."""
        return self in (Op.EQ, Op.NE, Op.IN, Op.NOT_IN)

    @property
    def is_negative(self) -> bool:
        """값이 같지 않은지 보는 연산인지 본다."""
        return self in (Op.NE, Op.NOT_IN)


class Grain(StrEnum):
    """시간 차원을 묶는 단위.

    `day`부터 `year`까지는 그 단위의 시작 시점으로 자른 값이다(2018-03-15 → month: 2018-03-01).
    `day_of_week`, `month_of_year`, `hour`는 날짜에서 뽑은 번호라서 서로 다른 해의 값이 한
    묶음이 된다(요일별, 월별 계절성, 시간대별). 요일은 월요일이 1이고 일요일이 7이다. 조건에는 이 번호를 적고,
    결과에는 요일 이름이 나온다.
    """

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    DAY_OF_WEEK = "day_of_week"
    MONTH_OF_YEAR = "month_of_year"
    HOUR = "hour"

    @property
    def is_extracted(self) -> bool:
        """날짜에서 뽑은 번호인지 본다."""
        return self in (Grain.DAY_OF_WEEK, Grain.MONTH_OF_YEAR, Grain.HOUR)

    @property
    def recurs_within_a_month(self) -> bool:
        """어느 달에도 같은 값이 모두 나와 기간을 정하지 않는지 본다."""
        return self in (Grain.DAY_OF_WEEK, Grain.HOUR)

    @property
    def number_names(self) -> tuple[str, ...]:
        """번호 대신 결과에 보일 이름. 1부터 차례로 놓는다. 번호를 그대로 보이면 비어 있다."""
        if self is Grain.DAY_OF_WEEK:
            return ("월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일")
        return ()

    def has_start(self, day: date) -> bool:
        """`day`가 이 단위의 시작일인지 본다. 주는 월요일에 시작한다."""
        starts = {
            Grain.WEEK: day.weekday() == 0,
            Grain.MONTH: day.day == 1,
            Grain.QUARTER: day.day == 1 and day.month in (1, 4, 7, 10),
            Grain.YEAR: (day.month, day.day) == (1, 1),
        }
        return starts.get(self, True)

    def has_number(self, number: float) -> bool:
        """날짜에서 뽑은 번호로 나올 수 있는 수인지 본다."""
        low, high = {Grain.DAY_OF_WEEK: (1, 7), Grain.MONTH_OF_YEAR: (1, 12), Grain.HOUR: (0, 23)}[self]
        return low <= number <= high and number == int(number)


class Aggregation(StrEnum):
    """여러 행의 값을 하나로 모으는 방식."""

    SUM = "SUM"
    COUNT = "COUNT"
    COUNT_DISTINCT = "COUNT_DISTINCT"
    AVG = "AVG"
    MEDIAN = "MEDIAN"
    MIN = "MIN"
    MAX = "MAX"
    PERCENTILE = "PERCENTILE"

    @property
    def counts_every_row(self) -> bool:
        """복제된 행을 그대로 더하므로 fan-out 되는 차원으로 나누지 못한다."""
        return self in (Aggregation.SUM, Aggregation.COUNT)

    @property
    def counts_items(self) -> bool:
        """행이나 서로 다른 값의 개수다."""
        return self in (Aggregation.COUNT, Aggregation.COUNT_DISTINCT)

    @property
    def adds_up(self) -> bool:
        """결과 행의 값을 더해 합계 행을 만들 수 있다."""
        return self in (Aggregation.SUM, Aggregation.COUNT, Aggregation.COUNT_DISTINCT)
