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
        found += [partner for partner in _partners(ref, dimensions, ontology) if partner not in dimensions]
    return found


def grouped_names(names: Collection[str], dimensions: list[Dimension], ontology: Ontology) -> list[str]:
    """`names`의 차원과, 거기에 붙인 차원의 결과 열 이름. 함께 나누는 차원이 `dimensions`에 있으면 그 이름을 쓴다."""
    grouped = {
        partner.ref for ref in dimensions if ref.ref in names for partner in _partners(ref, dimensions, ontology)
    }
    return [ref.ref for ref in with_grouped(dimensions, ontology) if ref.ref in names or ref.ref in grouped]


def grouped_split(measure: Measure, dimensions: list[Dimension], ontology: Ontology) -> dict[str, str | None]:
    """붙인 차원까지 바꾼 `split_by`. 대신 쓸 차원의 `group_with`로 바꾸거나 함께 뺀다."""
    found = dict(measure.split_by)
    for ref in dimensions:
        if ref.ref not in measure.split_by:
            continue
        target = measure.split_by[ref.ref]
        partners = _partners(ref, dimensions, ontology)
        instead = [None] * len(partners) if target is None else ontology.dimensions[target].group_with
        found |= {
            partner.ref: id_ for partner, id_ in zip(partners, instead, strict=True) if partner not in dimensions
        }
    return found


def _partners(ref: Dimension, dimensions: list[Dimension], ontology: Ontology) -> list[Dimension]:
    """짝의 둘째 값이나 `group_with`에 적힌 차원. `dimensions`에 이미 있으면 그것을 쓴다."""
    if isinstance(ref, PairDimension):
        return [SecondOfPair(pair=ref.pair, name=ref.name)]
    if not isinstance(ref, DimensionRef) or ref.id is None:
        return []
    given = {other.id: other for other in dimensions if isinstance(other, DimensionRef)}
    return [given.get(id_) or DimensionRef(id=id_) for id_ in ontology.dimensions[ref.id].group_with]
