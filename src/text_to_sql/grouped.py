"""`group_with`로 늘 함께 나누는 차원을 붙인다."""

from collections.abc import Collection

from text_to_sql.ir import (
    Dimension,
    DimensionRef,
    Measure,
    PairDimension,
    SecondOfPair,
)
from text_to_sql.ontology import Ontology


def with_grouped(dimensions: list[Dimension], ontology: Ontology) -> list[Dimension]:
    """차원마다 `group_with`의 차원이나 짝의 둘째 값을 바로 뒤에 붙인다."""
    found: list[Dimension] = []
    for ref in dimensions:
        found.append(ref)
        if isinstance(ref, PairDimension):
            found.append(SecondOfPair(pair=ref.pair, name=ref.name))
        found += [DimensionRef(id=id_) for id_ in _attached(ref, dimensions, ontology)]
    return found


def grouped_names(names: Collection[str], dimensions: list[Dimension], ontology: Ontology) -> list[str]:
    """`names`의 차원과, 거기에 붙인 차원의 결과 열 이름."""
    return [ref.ref for ref in with_grouped([ref for ref in dimensions if ref.ref in names], ontology)]


def grouped_split(measure: Measure, dimensions: list[Dimension], ontology: Ontology) -> dict[str, str | None]:
    """붙인 차원까지 바꾼 `split_by`. 대신 쓸 차원의 `group_with`로 바꾸거나 함께 뺀다."""
    found = dict(measure.split_by)
    for ref in dimensions:
        if ref.ref not in measure.split_by:
            continue
        target = measure.split_by[ref.ref]
        partners = dict.fromkeys(_group_with(ref, ontology)) if target is None else _partners(ref, target, ontology)
        found |= {id_: partners[id_] for id_ in _attached(ref, dimensions, ontology)}
    return found


def split_mismatches(measure: Measure, dimensions: list[Dimension], ontology: Ontology) -> list[str]:
    """대신 쓸 차원의 `group_with`와 짝이 맞지 않는 `split_by`의 이름."""
    return [
        ref.ref
        for ref in dimensions
        if (target := measure.split_by.get(ref.ref)) is not None
        and len(_group_with(ref, ontology)) != len(ontology.dimensions[target].group_with)
    ]


def _partners(ref: Dimension, target: str, ontology: Ontology) -> dict[str, str | None]:
    return dict(zip(_group_with(ref, ontology), ontology.dimensions[target].group_with, strict=True))


def _group_with(ref: Dimension, ontology: Ontology) -> list[str]:
    return ontology.dimensions[ref.id].group_with if isinstance(ref, DimensionRef) and ref.id is not None else []


def _attached(ref: Dimension, dimensions: list[Dimension], ontology: Ontology) -> list[str]:
    taken = {other.ref for other in dimensions}
    return [id_ for id_ in _group_with(ref, ontology) if id_ not in taken]
