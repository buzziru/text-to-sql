import descriptions

from text_to_sql.ontology import load_ontology

METRICS = "ontology/metrics/a.yaml"


def metrics(description: str) -> str:
    return f"metrics:\n  - id: a\n    description: {description}\n  - id: b\n    description: 그대로\n"


def test_changed_ids_are_items_not_files() -> None:
    before = {METRICS: metrics("옛 설명"), "ontology/concepts/A.yaml": "id: a_concept\n"}
    after = {
        METRICS: metrics("새 설명"),
        "ontology/dimensions/c.yaml": "id: c\n",
        "ontology/concepts/A.yaml": "id: changed\n",
    }
    assert descriptions.changed_ids(before, after) == {"a", "c"}


def test_every_kind_of_source_is_shown() -> None:
    ontology = load_ontology()
    shown = {
        id_: [name for name, _ in descriptions.sources(item, ontology)]
        for id_, item in {**ontology.dimensions, **ontology.metrics}.items()
    }
    assert shown["item_price"] == ["order_item.price"]
    assert shown["late_delivery_status"] == ["late_delivery"]
    assert shown["average_order_value"] == ["product_amount", "order_count"]
    assert shown["average_answer_hours"] == ["review.review_created_date", "review.review_answered_at"]
    assert not [id_ for id_ in ontology.dimensions if not shown[id_]]
