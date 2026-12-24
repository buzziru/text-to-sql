"""두 질의 결과가 같은 표인지 본다. 규칙은 `eval/CLAUDE.md`의 비교 절에 있다."""

import math
from collections.abc import Sequence
from datetime import datetime, time
from decimal import Decimal

type Row = tuple[object, ...]


def same_result(
    expected: Sequence[Row], actual: Sequence[Row], keys: int, sort_columns: Sequence[int] = ()
) -> bool:
    """열은 위치로 맞춘다. 앞의 `keys`개 열은 차원이고, 그 값의 조합으로 행을 맞춘 뒤 나머지 열을 비교한다.

    `sort_columns`는 정렬 기준인 열의 위치다. 있으면 그 열의 값이 두 결과에서 같은 순서로 놓였는지도 본다.
    """
    if len(expected) != len(actual):
        return False
    wanted, got = _by_key(expected, keys), _by_key(actual, keys)
    if len(wanted) != len(expected) or wanted.keys() != got.keys():
        return False
    if not all(_same_values(values, got[key]) for key, values in wanted.items()):
        return False
    return all(
        _same_values([row[i] for i in sort_columns], [other[i] for i in sort_columns])
        for row, other in zip(expected, actual, strict=True)
    )


def _by_key(rows: Sequence[Row], keys: int) -> dict[Row, Row]:
    return {tuple(_plain(value) for value in row[:keys]): row[keys:] for row in rows}


def _same_values(expected: Sequence[object], actual: Sequence[object]) -> bool:
    return len(expected) == len(actual) and all(_same(a, b) for a, b in zip(expected, actual, strict=True))


def _same(expected: object, actual: object) -> bool:
    a, b = _plain(expected), _plain(actual)
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9)
    return type(a) is type(b) and a == b


def _plain(value: object) -> object:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, Decimal)):
        return float(value)
    if isinstance(value, datetime) and value.time() == time.min:
        return value.date()
    return value
