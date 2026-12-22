import copy
import shutil

import pytest
from pydantic import TypeAdapter

from text_to_sql.config import ONTOLOGY_DIR, PROJECT_ROOT
from text_to_sql.ontology import SECTIONS, chained_type, load_ontology, reference_problems

ONTOLOGY = load_ontology()
CHECKS = PROJECT_ROOT / "sql" / "checks"
ITEMS = [(name, id_, item) for name in SECTIONS for id_, item in vars(ONTOLOGY)[name].items()]
each_item = pytest.mark.parametrize("name, item", [(n, i) for n, _, i in ITEMS], ids=[f"{n}-{k}" for n, k, _ in ITEMS])


def key_paths(node, path=()):
    if isinstance(node, dict):
        for key, value in node.items():
            yield (*path, key)
            yield from key_paths(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from key_paths(value, (*path, index))


def changed(item, path, change):
    item = copy.deepcopy(item)
    node = item
    for step in path[:-1]:
        node = node[step]
    change(node, path[-1])
    return item


def misspell(node, key):
    node[f"{key}_x"] = node.pop(key)


def empty(node, key):
    node[key] = None


@each_item
@pytest.mark.parametrize("change", [misspell, empty])
def test_every_misspelled_or_empty_key_is_rejected(name, item, change):
    adapter = TypeAdapter(SECTIONS[name].model)
    accepted = []
    for path in key_paths(item):
        try:
            adapter.validate_python(changed(item, path, change))
            accepted.append(path)
        except ValueError:
            pass
    assert accepted == []


FREE_TEXT = {"id", "name", "description", "aliases", "data_type", "text", "null_label", "labels", "unknown_when"}
CHECKED_ELSEWHERE = {
    "table", "column", "condition", "value", "operator", "type", "aggregation", "operation", "time_grains", "grain",
    "null_policy", "severity", "value_domain",
}
REFERENCED = ["concepts", "relationships", "metrics", "dimensions", "rules", "constraints"]


def reference_paths(item):
    for path in key_paths(item):
        node = item
        for step in path:
            node = node[step]
        if not FREE_TEXT | CHECKED_ELSEWHERE >= {path[-1]} and not set(path) & {"value_domain", "labels"}:
            if isinstance(node, str):
                yield path
            elif isinstance(node, list) and node and isinstance(node[0], str):
                yield (*path, 0)


def test_every_broken_reference_is_reported():
    missed, total = [], 0
    for name in REFERENCED:
        for id_, item in vars(ONTOLOGY)[name].items():
            for path in reference_paths(item):
                total += 1
                broken = copy.copy(vars(ONTOLOGY)[name])
                broken[id_] = changed(item, path, lambda node, key: node.__setitem__(key, "missing"))
                if not list(reference_problems(type(ONTOLOGY)(**{**vars(ONTOLOGY), name: broken}), CHECKS)):
                    missed.append((name, id_, path))
    assert missed == []
    assert total > 100


@pytest.mark.parametrize("name, id_, change", [
    ("relationships", "customer_writes_reviews", {"type": "one_to_one"}),
    ("relationships", "customer_writes_reviews", {"target": "payment"}),
    ("dimensions", "customer_state", {"labels": {True: "a", False: "b"}}),
    ("dimensions", "late_delivery_status", {"labels": {True: "a"}}),
    ("dimensions", "customer_state", {"aliases": ["매출", "매출"]}),
    ("concepts", "seller", {"attributes": ONTOLOGY.concepts["seller"]["attributes"] * 2}),
])
def test_inconsistent_definition_is_reported(name, id_, change):
    items = {**vars(ONTOLOGY)[name], id_: {**vars(ONTOLOGY)[name][id_], **change}}
    assert list(reference_problems(type(ONTOLOGY)(**{**vars(ONTOLOGY), name: items}), CHECKS))


@pytest.mark.parametrize("name, id_, change", [
    ("constraints", "order_basic", {"severity": "error"}),
    ("constraints", "order_basic", {"check": "purchase_after_approval"}),
    ("constraints", "order_basic", {"severity": "info"}),
    ("constraints", "order_basic", {"conditions": [{"left": "a", "operator": "="}]}),
    ("constraints", "order_basic", {"conditions": [{"left": "a", "operator": "=", "right": "b", "value": 1}]}),
    ("metrics", "product_revenue", {"source": {"table": "t", "column": "a", "operation": "add"}}),
    ("metrics", "product_revenue", {"source": {"table": "t", "column": ["a", "b"]}}),
    ("dimensions", "purchase_date", {"aliases": [{"text": "a", "grain": "hour"}], "time_grains": ["day"]}),
])
def test_invalid_combination_is_rejected(name, id_, change):
    with pytest.raises(ValueError):
        TypeAdapter(SECTIONS[name].model).validate_python({**vars(ONTOLOGY)[name][id_], **change})


@pytest.mark.parametrize("types, expected", [
    (["one_to_many", "one_to_one"], "one_to_many"),
    (["many_to_one", "one_to_one"], "many_to_one"),
    (["one_to_one", "one_to_one"], "one_to_one"),
    (["many_to_one", "one_to_many"], "many_to_many"),
])
def test_chained_type(types, expected):
    assert chained_type(types) == expected


@pytest.fixture
def root(tmp_path):
    shutil.copytree(ONTOLOGY_DIR, tmp_path / "ontology")
    shutil.copytree(CHECKS, tmp_path / "sql" / "checks")
    return tmp_path / "ontology"


def test_copy_loads(root):
    assert load_ontology(root) == ONTOLOGY


@pytest.mark.parametrize("path, change, message", [
    ("dimensions/copy.yaml", lambda root: (root / "dimensions/customer_state.yaml").read_text("utf-8"), "중복 id"),
    ("metrics/review.yaml", lambda root: "metric: []", "맨 위 키"),
    ("notes/a.yaml", lambda root: "id: a", "읽는 곳이 없는 파일"),
    ("constraints/order.yaml", lambda root: (root / "constraints/order.yaml").read_text("utf-8").replace(
        "rule: valid_order", "rule: missing"), "없는 이름 missing"),
])
def test_load_fails_on_broken_files(root, path, change, message):
    text = change(root)
    (root / path).parent.mkdir(exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_ontology(root)
