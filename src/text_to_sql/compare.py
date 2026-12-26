"""두 질의 결과가 같은 표인지 본다. 규칙은 `eval/CLAUDE.md`의 비교 절에 있다."""

import json
import math
import re
from collections import defaultdict
from collections.abc import Collection, Hashable, Iterable, Sequence
from datetime import datetime, time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from text_to_sql.ir import IR
from text_to_sql.values import Op

type Row = tuple[object, ...]
type _Item = dict[str, Any]

_STEP = re.compile(r"(\d+)\D*(?:→|->)\D*(\d+)\D*")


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


def same_answer(
    expected: Sequence[Row],
    actual: Sequence[Row],
    keys: int,
    sort_columns: Sequence[int] = (),
    unnamed: Sequence[int] = (),
    blanks: Collection[object] = (),
) -> bool:
    """LLM이 낸 답을 정답과 비교한다. 열은 값으로 맞추므로 이름과 순서를 보지 않고, 더 붙은 열은 넘어간다.

    앞의 `keys`개 열은 차원이다. 모든 행에서 값이 같은 차원 열은 답에 없어도 된다. `sort_columns`는
    질문이 순서를 지시한 열의 위치다. 비면 행 순서를 보지 않는다. `unnamed`는 답마다 이름을 달리 지을 수
    있어 보지 않는 열의 위치다. `blanks`는 빈 값을 부르는 이름이고 NULL과 같게 본다.
    수인 차원 열은 다음 수로 넘어가는 단계의 이름("1→2", "1차 → 2차")으로 적은 열과도 맞춘다.
    """
    if len(expected) != len(actual):
        return False
    if not expected:
        return True
    expected, actual = (
        [tuple(_named(value, blanks) for value in row) for row in rows] for rows in (expected, actual)
    )
    given = len(actual[0])
    actual = [(*row, *map(_step_start, row)) for row in actual]
    needed = [
        i
        for i in range(len(expected[0]))
        if i not in unnamed and (i >= keys or not _is_dispensable([row[i] for row in expected]))
    ]
    needed.sort(key=lambda i: -len({row[i] for row in expected}))
    choices = [
        [
            j
            for j in range(len(actual[0]) if i < keys else given)
            if _same_rows([(value,) for value in _cut(expected, i, actual, j)], [(row[j],) for row in actual])
        ]
        for i in needed
    ]
    if not all(choices):
        return False
    columns = [tuple((type(row[j]), row[j]) for row in actual) for j in range(len(actual[0]))]

    def matches(chosen: list[int]) -> bool:
        """`needed`의 앞에서부터 `chosen`까지 맞췄을 때 나머지 열도 맞출 수 있는지.

        행을 잘 가르는 열부터 맞추고, 값이 똑같은 열은 하나만 넣어 본다.
        """
        if chosen:
            pairs = zip(needed, chosen, strict=False)
            wanted = list(zip(*(_cut(expected, i, actual, j) for i, j in pairs), strict=True))
            if not _same_rows(wanted, [tuple(row[j] for j in chosen) for row in actual]):
                return False
            if len(chosen) == len(needed):
                ordered = [(needed.index(i), chosen[needed.index(i)]) for i in sort_columns]
                return all(
                    _same(row[i], other[j]) for row, other in zip(wanted, actual, strict=True) for i, j in ordered
                )
        unused = {(columns[j], j >= given): j for j in reversed(choices[len(chosen)]) if j not in chosen}
        return any(matches([*chosen, j]) for j in sorted(unused.values()))

    return matches([])


def _named(value: object, blanks: Collection[object]) -> object:
    if not isinstance(value, Hashable):
        return str(value)
    return None if value in blanks else value


def _cut(expected: Sequence[Row], i: int, actual: Sequence[Row], j: int) -> list[object]:
    """정답의 `i`열. 답의 `j`열이 DECIMAL이면 두 값의 한가운데에 놓인 중앙값의 마지막 자리를 버린다."""
    column = [row[i] for row in expected]
    found = [row[j] for row in actual if row[j] is not None]
    if not found or not all(isinstance(value, Decimal) for value in found):
        return column
    places = max(-int(value.as_tuple().exponent) for value in found if isinstance(value, Decimal))
    return [_floor_half(value, 10**places) if places and isinstance(value, float) else value for value in column]


def _floor_half(value: float, scale: int) -> float:
    units = value * scale
    return math.floor(units) / scale if math.isclose(units - math.floor(units), 0.5, abs_tol=1e-6) else value


def _step_start(value: object) -> int | str:
    """"1→2"처럼 다음 수로 넘어가는 단계의 이름이면 앞의 수. 아니면 어떤 차원값과도 맞지 않는 빈 문자열."""
    found = _STEP.fullmatch(value) if isinstance(value, str) else None
    return int(found[1]) if found and int(found[2]) == int(found[1]) + 1 else ""


def _is_dispensable(values: Sequence[object]) -> bool:
    return len(set(values)) == 1 and (len(values) > 1 or isinstance(values[0], bool))


def _same_rows(expected: Sequence[Row], actual: Sequence[Row]) -> bool:
    wanted, got = _by_words(expected), _by_words(actual)
    return wanted.keys() == got.keys() and all(_pair_up(rows, got[key]) for key, rows in wanted.items())


def _by_words(rows: Sequence[Row]) -> dict[Row, list[list[float]]]:
    """수가 아닌 값의 조합마다 그 행들의 수를 모은다. 수는 자리마다 오차가 있어 키로 쓰지 못한다."""
    groups: dict[Row, list[list[float]]] = defaultdict(list)
    for row in rows:
        values = [_plain(value) for value in row]
        key = tuple((float,) if isinstance(value, float) else (type(value), value) for value in values)
        groups[key].append([value for value in values if isinstance(value, float)])
    return {key: sorted(numbers) for key, numbers in groups.items()}


def _pair_up(expected: list[list[float]], actual: list[list[float]]) -> bool:
    if len(expected) != len(actual):
        return False
    left = list(actual)
    for numbers in expected:
        found = next((i for i, other in enumerate(left) if _same_values(numbers, other)), None)
        if found is None:
            return False
        del left[found]
    return True


def ir_key(model: IR) -> str:
    """`eval/CLAUDE.md` 비교 절의 IR 일치가 비교하는 값. 정한 것만 빼므로 IR에 더한 필드는 저절로 비교한다."""
    def comparable(item: _Item) -> _Item:
        if item.get("op") in (Op.IN, Op.NOT_IN):
            item["value"] = _unordered(item["value"])
        if item.get("filters"):
            item["filters"] = _sorted_filters(item["filters"])
        return {k: v for k, v in item.items() if k != "name"}

    def dump(node: BaseModel) -> _Item:
        return json.loads(node.model_dump_json(), object_hook=comparable)

    dimensions = {d.ref: dump(d) for d in model.dimensions}
    for dimension in dimensions.values():
        if "filters" in dimension:
            dimension["filters"] = _sorted_filters(dimension["filters"])

    def resolve_measure(measure: _Item) -> _Item:
        measure["filters"] = _sorted_filters(measure["filters"])
        measure["split_by"] = _unordered([dimensions[ref], target] for ref, target in measure["split_by"].items())
        return measure

    def resolve_calc(calc: _Item) -> _Item:
        if "split_by" in calc:
            resolve_measure(calc)
        if "within" in calc:
            calc["within"] = _unordered(dimensions[ref] for ref in calc["within"])
        if calc.get("along") is not None:
            calc["along"] = dimensions[calc["along"]]
        return calc

    metrics = {}
    for metric in model.metrics:
        metrics[metric.ref] = resolve_measure(dump(metric))
        metrics[metric.ref]["calc"] = [resolve_calc(calc) for calc in metrics[metric.ref]["calc"]]

    key = dump(model)
    key["metrics"] = _unordered(metrics.values())
    key["dimensions"] = _unordered(dimensions.values())
    key["filters"] = _sorted_filters(key["filters"])
    for having in key["having"]:
        if "dimension" in having:
            having["dimension"] = dimensions[having["dimension"]]
        if "column" in having:
            having["column"] = metrics[having["column"]]
    key["having"] = _unordered(key["having"])
    if model.spread is not None:
        key["spread"]["dimension"] = dimensions[model.spread.dimension]
    if model.limit is None:
        del key["order_by"]
    else:
        key["limit"]["per"] = _unordered(dimensions[ref] for ref in model.limit.per)
        for order in key["order_by"]:
            order["by"] = (metrics | dimensions)[order["by"]]
    return json.dumps(key, sort_keys=True)


def _unordered(items: Iterable[Any]) -> list[Any]:
    return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))


def _sorted_filters(filters: list[_Item]) -> list[_Item]:
    return _unordered({**f, "filters": _sorted_filters(f["filters"])} if "filters" in f else f for f in filters)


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
