"""IR과 온톨로지가 함께 쓰는 값의 타입."""

from enum import StrEnum
from typing import Annotated

from pydantic import Field

Params = dict[str, Annotated[int, Field(strict=True)]]


class Grain(StrEnum):
    """시간 차원을 묶는 단위.

    `day`부터 `year`까지는 그 단위의 시작 시점으로 자른 값이다(2018-03-15 → month: 2018-03-01).
    `day_of_week`, `month_of_year`, `hour`는 날짜에서 뽑은 번호라서 서로 다른 해의 값이 한
    묶음이 된다(요일별, 월별 계절성, 시간대별).
    """

    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    DAY_OF_WEEK = "day_of_week"
    MONTH_OF_YEAR = "month_of_year"
    HOUR = "hour"


class PeriodUnit(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
