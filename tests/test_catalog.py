from collections.abc import Iterator

import duckdb
import pytest
import yaml

from text_to_sql.catalog import MOST_VALUES, dimension_values, system_prompt
from text_to_sql.config import DB_PATH
from text_to_sql.ontology import load_ontology

ONTOLOGY = load_ontology()


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def section(prompt: str, title: str) -> object:
    [body] = [part for part in prompt.split("\n## ") if part.startswith(f"{title}\n")]
    return yaml.safe_load(body.removeprefix(title))


def test_every_item_is_in_the_prompt() -> None:
    prompt = system_prompt(ONTOLOGY, {})
    for title, items in {
        "지표": ONTOLOGY.metrics,
        "차원": ONTOLOGY.dimensions,
        "업무 규칙": ONTOLOGY.rules,
        "개체": ONTOLOGY.concepts,
        "파라미터": ONTOLOGY.parameters,
        "기준일": ONTOLOGY.reference_dates,
    }.items():
        shown = section(prompt, title)
        assert isinstance(shown, list)
        assert [item["id"] for item in shown] == list(items)
    for title, items in {
        "되물을 말": ONTOLOGY.ambiguous_terms,
        "뜻을 정한 말": ONTOLOGY.defined_terms,
        "분석에 쓰지 않는 컬럼": ONTOLOGY.excluded_columns,
    }.items():
        shown = section(prompt, title)
        assert isinstance(shown, list)
        assert len(shown) == len(items) > 0


def test_names_of_blank_values_are_shown() -> None:
    shown = section(system_prompt(ONTOLOGY, {}), "차원")
    assert isinstance(shown, list)
    assert {item["id"]: set(item["null_labels"]) for item in shown} == {
        id_: ONTOLOGY.null_labels(id_) for id_ in ONTOLOGY.dimensions
    }


def test_items_come_with_what_they_refer_to() -> None:
    shown = section(system_prompt(ONTOLOGY, {}), "지표")
    assert isinstance(shown, list)
    [average] = [item for item in shown if item["id"] == "average_order_value"]
    assert average["refers_to"] == {
        id_: ONTOLOGY.metrics[id_].description.strip() for id_ in ("product_amount", "order_count")
    }


def test_values_of_dimensions_with_few_values_are_listed(con: duckdb.DuckDBPyConnection) -> None:
    values = dimension_values(con, ONTOLOGY)
    states = con.execute("SELECT DISTINCT customer_state FROM gold.fact_orders ORDER BY 1").fetchall()
    assert values["customer_state"] == [state for (state,) in states]
    assert "customer_city" not in values
    assert max(map(len, values.values())) <= MOST_VALUES
    shown = section(system_prompt(ONTOLOGY, values), "차원의 값")
    assert isinstance(shown, dict)
    assert {id_: shown[id_] for id_ in values} == values
    assert "customer_city" in shown
