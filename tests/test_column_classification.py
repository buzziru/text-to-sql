"""silver와 gold의 컬럼이 모두 온톨로지에 쓰이거나 `ontology/excluded_columns.yaml`에 있는지 본다."""

import re
from collections.abc import Iterator
from dataclasses import replace

import pytest

from text_to_sql.database import conn_db
from text_to_sql.ontology import Ontology, load_ontology

type Column = tuple[str, str]

ONTOLOGY = load_ontology()


@pytest.fixture(scope="module")
def columns() -> set[Column]:
    with conn_db() as con:
        return set(con.execute(
            "SELECT table_schema || '.' || table_name, column_name FROM information_schema.columns"
            " WHERE table_schema IN ('silver', 'gold')"
        ).fetchall())


def names(value: str | list[str]) -> list[str]:
    return value if isinstance(value, list) else [value]


def attribute_column(ontology: Ontology, concept: str, attribute: str) -> Column:
    source = next(a["source"] for a in ontology.concepts[concept]["attributes"] if a["id"] == attribute)
    return source["table"], source["column"]


def answering_columns(ontology: Ontology, columns: set[Column]) -> set[Column]:
    used = {
        attribute_column(ontology, item["source"]["concept"], item["source"]["attribute"])
        for item in ontology.dimensions.values() if "concept" in item["source"]
    }
    for item in ontology.metrics.values():
        if "source" in item:
            used |= {(item["source"]["table"], column) for column in names(item["source"]["column"])}
    for rule in ontology.rules.values():
        words = set(re.findall(r"\w+", rule["condition"]))
        used |= {(table, column) for table, column in columns if table == rule["scope"]["table"] and column in words}
    return used


def key_columns(ontology: Ontology) -> set[Column]:
    keys = {
        attribute_column(ontology, id_, attribute)
        for id_, concept in ontology.concepts.items() for attribute in names(concept["identity"]["attribute"])
    }
    for relationship in ontology.relationships.values():
        if "via" not in relationship["mapping"]:
            keys |= {(end["table"], end["column"]) for end in relationship["mapping"].values()}
    return keys


def classification_problems(ontology: Ontology, columns: set[Column]) -> Iterator[str]:
    excluded: set[Column] = set()
    for item in ontology.excluded_columns.values():
        for entry in item["columns"]:
            found = {(table, column) for table, column in columns if entry in (table, f"{table}.{column}")}
            if not found:
                yield f"없는 컬럼: {entry}"
            excluded |= found
    used = answering_columns(ontology, columns) | key_columns(ontology)
    for table, column in sorted(excluded & used):
        yield f"뺐는데 쓰는 컬럼: {table}.{column}"
    from_silver = {column for table, column in used if table.startswith("silver.")}
    for table, column in sorted(columns - used - excluded):
        if not (table.startswith("gold.") and column in from_silver):
            yield f"분류하지 않은 컬럼: {table}.{column}"


def test_every_column_is_used_or_excluded(columns: set[Column]) -> None:
    assert list(classification_problems(ONTOLOGY, columns)) == []


def with_excluded(*entries: str) -> Ontology:
    extra = {"extra": {"id": "extra", "reason": "시험", "columns": list(entries)}}
    return replace(ONTOLOGY, excluded_columns=ONTOLOGY.excluded_columns | extra)


def test_unclassified_column_is_reported(columns: set[Column]) -> None:
    added = columns | {("gold.order_lines", "quantity")}
    assert list(classification_problems(ONTOLOGY, added)) == ["분류하지 않은 컬럼: gold.order_lines.quantity"]


def test_wrong_exclusion_is_reported(columns: set[Column]) -> None:
    ontology = with_excluded(
        "silver.products.no_such_column", "silver.order_payments.payment_type", "silver.order_items.product_id"
    )
    assert list(classification_problems(ontology, columns)) == [
        "없는 컬럼: silver.products.no_such_column",
        "뺐는데 쓰는 컬럼: silver.order_items.product_id",
        "뺐는데 쓰는 컬럼: silver.order_payments.payment_type",
    ]
