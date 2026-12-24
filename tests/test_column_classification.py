"""silver와 gold의 컬럼이 모두 온톨로지에 쓰이거나 `ontology/excluded_columns.yaml`에 있는지 본다."""

import re
from collections.abc import Iterator
from dataclasses import replace

import pytest

from text_to_sql.copies import gold_copies
from text_to_sql.database import conn_db
from text_to_sql.ontology import AttributeRef, BaseMetric, DirectMapping, ExcludedColumns, Ontology, load_ontology

type Column = tuple[str, str]

ONTOLOGY = load_ontology()


@pytest.fixture(scope="module")
def columns() -> set[Column]:
    with conn_db() as con:
        return set(con.execute(
            "SELECT table_schema || '.' || table_name, column_name FROM information_schema.columns"
            " WHERE table_schema IN ('silver', 'gold')"
        ).fetchall())


def attribute_column(ontology: Ontology, concept: str, attribute: str) -> Column:
    source = ontology.concepts[concept].attribute(attribute).source
    return source.table, source.column


def answering_columns(ontology: Ontology, columns: set[Column]) -> set[Column]:
    used = {
        attribute_column(ontology, item.source.concept, item.source.attribute)
        for item in ontology.dimensions.values() if isinstance(item.source, AttributeRef)
    }
    for item in ontology.metrics.values():
        if isinstance(item, BaseMetric):
            used |= {(item.source.table, column) for column in item.source.columns}
    for rule in ontology.rules.values():
        words = set(re.findall(r"\w+", rule.condition))
        used |= {(table, column) for table, column in columns if table == rule.scope.table and column in words}
    return used


def key_columns(ontology: Ontology) -> set[Column]:
    """관계의 두 끝과, 개념의 속성이 있는 테이블마다 그 개념의 식별자."""
    keys = {
        (attribute.source.table, column)
        for concept in ontology.concepts.values()
        for attribute in concept.attributes for column in concept.identity_columns
    }
    for relationship in ontology.relationships.values():
        if isinstance(mapping := relationship.mapping, DirectMapping):
            keys |= {(end.table, end.column) for end in (mapping.source, mapping.target)}
    return keys


def moved_with(used: set[Column]) -> set[Column]:
    """`used`와, gold가 계산하지 않고 그대로 옮겨 `used`와 이어진 컬럼."""
    pairs = [((made, name), origin) for (made, origin), name in gold_copies().items()]
    found = set(used)
    while added := {column for pair in pairs if found & set(pair) for column in pair} - found:
        found |= added
    return found


def classification_problems(ontology: Ontology, columns: set[Column]) -> Iterator[str]:
    excluded: set[Column] = set()
    for item in ontology.excluded_columns.values():
        for entry in item.columns:
            found = {(table, column) for table, column in columns if entry in (table, f"{table}.{column}")}
            if not found:
                yield f"없는 컬럼: {entry}"
            excluded |= found
    used = answering_columns(ontology, columns) | key_columns(ontology)
    for table, column in sorted(excluded & used):
        yield f"뺐는데 쓰는 컬럼: {table}.{column}"
    for table, column in sorted(columns - moved_with(used) - excluded):
        yield f"분류하지 않은 컬럼: {table}.{column}"


def test_every_column_is_used_or_excluded(columns: set[Column]) -> None:
    assert list(classification_problems(ONTOLOGY, columns)) == []


def with_excluded(*entries: str) -> Ontology:
    extra = {"extra": ExcludedColumns(id="extra", reason="시험", columns=list(entries))}
    return replace(ONTOLOGY, excluded_columns=ONTOLOGY.excluded_columns | extra)


def test_unclassified_column_is_reported(columns: set[Column]) -> None:
    added = columns | {("gold.order_lines", "quantity")}
    assert list(classification_problems(ONTOLOGY, added)) == ["분류하지 않은 컬럼: gold.order_lines.quantity"]


def test_wrong_exclusion_is_reported(columns: set[Column]) -> None:
    ontology = with_excluded(
        "silver.products.no_such_column", "silver.order_payments.payment_type", "gold.fact_order_items.product_id"
    )
    assert list(classification_problems(ontology, columns)) == [
        "없는 컬럼: silver.products.no_such_column",
        "뺐는데 쓰는 컬럼: gold.fact_order_items.product_id",
        "뺐는데 쓰는 컬럼: silver.order_payments.payment_type",
    ]
