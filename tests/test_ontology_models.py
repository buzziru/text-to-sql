import copy
import shutil
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from pydantic import BaseModel, TypeAdapter
from rule_sql import LOADED as ONTOLOGY

from text_to_sql.config import ONTOLOGY_DIR, PROJECT_ROOT
from text_to_sql.ontology import SECTIONS, Ontology, RuleRef, chained_type, load_ontology, reference_problems
from text_to_sql.values import Grain, Op, Scalar

type Item = dict[str, Any]
type KeyPath = tuple[str | int | bool, ...]
type Change = Callable[[Item, Any], None]


class Violation(NamedTuple):
    section: str
    id: str
    change: Item
    message: str


class BrokenFile(NamedTuple):
    path: str
    text: Callable[[Path], str]
    message: str


class Definition(NamedTuple):
    section: str
    id: str
    item: Item


CHECKS = PROJECT_ROOT / "sql" / "checks"


def with_lists(value: object) -> object:
    if isinstance(value, dict):
        return {key: with_lists(item) for key, item in value.items()}
    return [with_lists(item) for item in value] if isinstance(value, (list, tuple)) else value


def as_written(item: BaseModel) -> Item:
    """모델을 YAML에 적은 꼴의 dict로 되돌린다. 적지 않은 키는 넣지 않는다."""
    return {key: with_lists(value) for key, value in item.model_dump(exclude_unset=True).items()}


def with_definition(section: str, id_: str, item: Item) -> Ontology:
    model = TypeAdapter(SECTIONS[section].model).validate_python(item)
    return replace(ONTOLOGY, **{section: {**getattr(ONTOLOGY, section), id_: model}})


DEFINITIONS = [
    Definition(name, id_, as_written(item)) for name in SECTIONS for id_, item in getattr(ONTOLOGY, name).items()
]
each_definition = pytest.mark.parametrize("case", DEFINITIONS, ids=[f"{d.section}-{d.id}" for d in DEFINITIONS])


def key_paths(node: object, path: KeyPath = ()) -> Iterator[KeyPath]:
    if isinstance(node, dict):
        for key, value in node.items():
            yield (*path, key)
            if key != "params":
                yield from key_paths(value, (*path, key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from key_paths(value, (*path, index))


def changed(item: Item, path: KeyPath, change: Change) -> Item:
    item = copy.deepcopy(item)
    node: Any = item
    for step in path[:-1]:
        node = node[step]
    change(node, path[-1])
    return item


def misspell(node: Item, key: str) -> None:
    node[f"{key}_x"] = node.pop(key)


def empty(node: Item, key: str) -> None:
    node[key] = None


def remove(node: Item, key: str) -> None:
    del node[key]


def blank(node: Item, key: str) -> None:
    if isinstance(node[key], str):
        node[key] = ""
    else:
        node[key] = None


def accepted_paths(section: str, item: Item, change: Change) -> list[KeyPath]:
    adapter = TypeAdapter(SECTIONS[section].model)
    accepted = []
    for path in key_paths(item):
        try:
            adapter.validate_python(changed(item, path, change))
            accepted.append(path)
        except ValueError:
            pass
    return accepted


@each_definition
@pytest.mark.parametrize("change", [misspell, empty, blank])
def test_every_misspelled_or_empty_key_is_rejected(case: Definition, change: Change) -> None:
    assert accepted_paths(case.section, case.item, change) == []


def test_only_optional_keys_can_be_removed() -> None:
    removable: dict[str, set[str]] = {}
    for name, _, item in DEFINITIONS:
        paths = accepted_paths(name, item, remove)
        removable.setdefault(name, set()).update(".".join(k for k in path if isinstance(k, str)) for path in paths)
    assert removable == OPTIONAL


FREE_TEXT = {
    "id", "name", "description", "aliases", "data_type", "text", "null_label", "labels", "unknown_when",
    "category", "related_terms", "term", "question", "label", "reason",
}
CHECKED_ELSEWHERE = {
    "table", "column", "condition", "value", "operator", "type", "aggregation", "operation", "time_grains", "grain",
    "null_policy", "severity", "value_domain", "columns",
}
OPTIONAL: dict[str, set[str]] = {
    "concepts": {"attributes.aliases", "attributes.merges_same_day", "attributes.value_domain"},
    "relationships": {"null_label"},
    "metrics": {"default_time_dimension"},
    "dimensions": {"aggregatable", "description", "group_with", "labels", "null_label", "result_notes"},
    "rules": {"applies_when", "unknown_when"},
    "constraints": {
        "applies_when", "attributes", "conditions", "conditions.tolerance", "conditions.when", "null_policy",
        "required_relationships",
    },
    "domain_knowledges": {"applies_to", "related_terms"},
    "ambiguous_terms": {"options.metric", "options.rule"},
    "defined_terms": set(),
    "calculation_rules": set(),
    "reference_dates": set(),
    "parameters": {"max_days_between"},
    "excluded_columns": set(),
}


def reference_paths(item: Item) -> Iterator[KeyPath]:
    for path in key_paths(item):
        node: Any = item
        for step in path:
            node = node[step]
        if not FREE_TEXT | CHECKED_ELSEWHERE >= {path[-1]} and not set(path) & {"value_domain", "labels"}:
            if isinstance(node, str):
                yield path
            elif isinstance(node, list) and node and isinstance(node[0], str):
                yield (*path, 0)


def test_every_broken_reference_is_reported() -> None:
    missed, total = [], 0
    for name, id_, item in DEFINITIONS:
        if name == "reference_dates":
            continue
        for path in reference_paths(item):
            total += 1
            broken = changed(item, path, lambda node, key: node.__setitem__(key, "missing"))
            if not list(reference_problems(with_definition(name, id_, broken), CHECKS)):
                missed.append((name, id_, path))
    assert missed == []
    assert total > 100


def with_item(violation: Violation) -> Item:
    item = getattr(ONTOLOGY, violation.section).get(violation.id)
    return {**(as_written(item) if item else {}), **violation.change}


SELLER = as_written(ONTOLOGY.concepts["seller"])
PRODUCT_TO_SELLER = {
    "id": "product_to_seller", "name": "가", "description": "가", "source": "product", "target": "seller",
    "type": "many_to_one",
    "mapping": {"source": {"table": "a", "column": "b"}, "target": {"table": "c", "column": "d"}},
}


@pytest.mark.parametrize("case", [
    Violation("relationships", "customer_writes_reviews", {"type": "one_to_one"}, "type이 via의"),
    Violation("relationships", "customer_writes_reviews", {"target": "payment"}, "이어지지 않는다"),
    Violation("dimensions", "customer_state", {"labels": {True: "a", False: "b"}}, "labels는"),
    Violation("dimensions", "customer_state", {"aliases": ["매출", "매출"]}, "별칭 매출"),
    Violation("metrics", "product_amount", {"aliases": ["가", "가"]}, "별칭 가"),
    Violation("metrics", "product_amount", {"aliases": ["배송비 비중"]}, "별칭 배송비 비중"),
    Violation("dimensions", "purchase_date", {"aliases": ["가", {"text": "가", "grain": "day"}]}, "별칭 가"),
    Violation("metrics", "late_delivery_rate", {"numerator": "late_delivery_rate"}, "없는 이름"),
    Violation("rules", "observable", {"condition": "a >= {missing_date}"}, "없는 이름 missing_date"),
    Violation("metrics", "repeat_rate_within", {"aliases": [{"text": "가", "params": {"days": 0}}]}, "1 이상"),
    Violation("metrics", "repeat_rate_within", {"aliases": [{"text": "가", "params": {"months": 1}}]}, "months"),
    Violation("dimensions", "late_delivery_status", {"source": {"rule": "repeat_within"}}, "값을 줄 곳이 없다"),
    Violation("constraints", "order_basic", {"applies_when": {"rule": "observable"}}, "값을 줄 곳이 없다"),
    Violation("parameters", "days", {"max_days_between": ["analysis_start_date", "없음"]}, "없는 이름 없음"),
    Violation(
        "parameters", "analysis_start_date",
        {"id": "analysis_start_date", "name": "가", "description": "가", "min": 1}, "기준일과 id가 겹친다",
    ),
    Violation("concepts", "seller", {"attributes": SELLER["attributes"] * 2}, "속성 id가 겹친다"),
    Violation("rules", "valid_order", {"condition": "order_status = 'shipped'"}, "조건에 없는 이름 delivered"),
    Violation("rules", "observable", {"applies_when": {"rule": "observable"}}, "자기 자신으로 돌아온다"),
    Violation("concepts", "coupon", {**SELLER, "id": "coupon"}, "닿지 않는 개념: ['coupon']"),
    Violation("relationships", "product_to_seller", PRODUCT_TO_SELLER, "고리가 있어"),
    Violation("dimensions", "customer_city", {"group_with": ["seller_state"]}, "다른 개념의 차원이 있다"),
])
def test_inconsistent_definition_is_reported(case: Violation) -> None:
    problems = list(reference_problems(with_definition(case.section, case.id, with_item(case)), CHECKS))
    assert any(case.message in problem for problem in problems)


def test_names_used_in_code_must_exist() -> None:
    rules = {id_: item for id_, item in ONTOLOGY.rules.items() if id_ != "valid_order"}
    used_dimensions = ["order_status", "purchase_number", "first_purchase_date"]
    used_concepts = ["order_item", "order_customer", "customer"]
    dimensions = {id_: item for id_, item in ONTOLOGY.dimensions.items() if id_ not in used_dimensions}
    concepts = {id_: item for id_, item in ONTOLOGY.concepts.items() if id_ not in used_concepts}
    dates = {id_: item for id_, item in ONTOLOGY.reference_dates.items() if id_ != "as_of_date"}
    broken = replace(ONTOLOGY, rules=rules, dimensions=dimensions, concepts=concepts, reference_dates=dates)
    names = ["valid_order", *used_dimensions, *used_concepts, "as_of_date"]
    assert {f"코드: 없는 이름 {name}" for name in names} <= set(reference_problems(broken, CHECKS))


def test_boolean_dimension_without_labels_is_reported() -> None:
    item = as_written(ONTOLOGY.dimensions["late_delivery_status"])
    del item["labels"]
    problems = list(reference_problems(with_definition("dimensions", "late_delivery_status", item), CHECKS))
    assert any("labels는" in problem for problem in problems)


def test_constraint_with_same_id_does_not_hide_dimension_problem() -> None:
    shared = "late_delivery_status"
    dimension = ONTOLOGY.dimensions[shared].model_copy(update={"source": RuleRef(rule="repeat_within")})
    constraint = ONTOLOGY.constraints["order_basic"].model_copy(update={"id": shared})
    ontology = replace(
        ONTOLOGY,
        dimensions={**ONTOLOGY.dimensions, shared: dimension},
        constraints={**ONTOLOGY.constraints, shared: constraint},
    )
    assert any("값을 줄 곳이 없다" in problem for problem in reference_problems(ontology, CHECKS))


@pytest.mark.parametrize("case", [
    Violation("constraints", "order_basic", {"severity": "error"}, "check는 error에만"),
    Violation("constraints", "order_basic", {"check": "purchase_after_approval"}, "check는 error에만"),
    Violation("constraints", "order_basic", {"severity": "info"}, "severity"),
    Violation("constraints", "order_basic", {"conditions": [{"left": "a", "operator": "="}]}, "하나만 적는다"),
    Violation(
        "constraints", "order_basic", {"conditions": [{"left": "a", "operator": "=", "right": "b", "value": 1}]},
        "하나만 적는다",
    ),
    Violation(
        "metrics", "product_amount", {"source": {"table": "t", "column": "a", "operation": "add"}}, "operation은",
    ),
    Violation("metrics", "product_amount", {"source": {"table": "t", "column": ["a", "b"]}}, "operation은"),
    Violation(
        "dimensions", "purchase_date", {"aliases": [{"text": "a", "grain": "hour"}], "time_grains": ["day"]}, "hour",
    ),
    Violation("dimensions", "customer_state", {"labels": {}}, "labels"),
    Violation("dimensions", "late_delivery_status", {"labels": {True: "a"}}, "labels"),
    Violation("dimensions", "customer_state", {"id": "customerState"}, "id"),
    Violation("concepts", "order_item", {"name": "Order Item"}, "name"),
])
def test_invalid_combination_is_rejected(case: Violation) -> None:
    with pytest.raises(ValueError, match=case.message):
        TypeAdapter(SECTIONS[case.section].model).validate_python(with_item(case))


class Accepted(NamedTuple):
    value: Scalar
    grain: Grain | None
    op: Op
    accepted: bool


@pytest.mark.parametrize("case", [
    Accepted(9, Grain.HOUR, Op.EQ, True),
    Accepted("9", Grain.HOUR, Op.EQ, False),
    Accepted(24, Grain.HOUR, Op.EQ, False),
    Accepted(24, Grain.HOUR, Op.GTE, True),
    Accepted(0, Grain.MONTH_OF_YEAR, Op.EQ, False),
    Accepted(13, Grain.MONTH_OF_YEAR, Op.EQ, False),
    Accepted(1.5, Grain.MONTH_OF_YEAR, Op.EQ, False),
    Accepted(0, Grain.DAY_OF_WEEK, Op.EQ, False),
    Accepted(7, Grain.DAY_OF_WEEK, Op.EQ, True),
    Accepted(8, Grain.DAY_OF_WEEK, Op.EQ, False),
    Accepted("2018-05-01", Grain.MONTH, Op.EQ, True),
    Accepted("2018-05-15", Grain.MONTH, Op.EQ, False),
    Accepted("2018-05-15", Grain.MONTH, Op.GTE, True),
    Accepted("2018-05-07", Grain.WEEK, Op.EQ, True),
    Accepted("2018-05-08", Grain.WEEK, Op.EQ, False),
    Accepted("2018-04-01", Grain.QUARTER, Op.EQ, True),
    Accepted("2018-05-01", Grain.QUARTER, Op.EQ, False),
    Accepted("2018-02-01", Grain.YEAR, Op.EQ, False),
    Accepted(5, Grain.MONTH, Op.EQ, False),
    Accepted("2018-05-01T09:00", Grain.MONTH, Op.GTE, False),
    Accepted("2018-05-01T09:00", None, Op.EQ, True),
    Accepted("2018-02-30", None, Op.GTE, False),
    Accepted("20180501", None, Op.GTE, False),
    Accepted("2018-W18-2", None, Op.GTE, False),
])
def test_time_dimension_accepts_values_of_its_grain(case: Accepted) -> None:
    item = ONTOLOGY.dimensions["purchase_date"]
    assert item.accepts(case.value, case.grain, case.op) == case.accepted


class Chain(NamedTuple):
    types: list[str]
    expected: str


@pytest.mark.parametrize("case", [
    Chain(["one_to_many", "one_to_one"], "one_to_many"),
    Chain(["many_to_one", "one_to_one"], "many_to_one"),
    Chain(["one_to_one", "one_to_one"], "one_to_one"),
    Chain(["many_to_one", "one_to_many"], "many_to_many"),
])
def test_chained_type(case: Chain) -> None:
    assert chained_type(case.types) == case.expected


@pytest.fixture
def root(tmp_path: Path) -> Path:
    shutil.copytree(ONTOLOGY_DIR, tmp_path / "ontology", ignore=shutil.ignore_patterns("CLAUDE.md"))
    shutil.copytree(CHECKS, tmp_path / "sql" / "checks")
    return tmp_path / "ontology"


def test_copy_loads(root: Path) -> None:
    assert load_ontology(root) == ONTOLOGY


def replaced(path: str, old: str, new: str, message: str) -> BrokenFile:
    return BrokenFile(path, lambda root: (root / path).read_text("utf-8").replace(old, new, 1), message)


@pytest.mark.parametrize("case", [
    BrokenFile(
        "dimensions/seller/r_score.yaml",
        lambda root: (root / "dimensions/customer/r_score.yaml").read_text("utf-8"),
        "중복 id",
    ),
    BrokenFile(
        "dimensions/customer/f_score.yaml",
        lambda root: (root / "dimensions/customer/r_score.yaml").read_text("utf-8"),
        "파일 이름이 id r_score와 다르다",
    ),
    BrokenFile("metrics/review.yaml", lambda root: "metric: []", "맨 위 키"),
    BrokenFile("metrics/review.yaml", lambda root: "", "맨 위 키"),
    BrokenFile("notes/a.yaml", lambda root: "id: a", "읽는 곳이 없는 파일"),
    replaced("constraints/order.yaml", "rule: valid_order", "rule: missing", "없는 이름 missing"),
    replaced(
        "constraints/temporal.yaml", "left: order.purchased_at", "left: order_item.shipping_limit_at",
        "없는 이름 order_item.shipping_limit_at",
    ),
    replaced("dimensions/product/product_category.yaml", "- 품목\n", "- 상품 폭\n", "별칭 상품 폭이 2곳에 있다"),
    replaced(
        "dimensions/product/product_category.yaml", "product_category_name_english", "product_width_cm",
        "product.product_width_cm의 별칭은 차원 product_category에 적는다",
    ),
    replaced("glossary.yaml", "- term: 배송비 부담", "- term: 매출", "별칭 매출이 2곳에 있다"),
    replaced("dimensions/order_customer/customer_state.yaml", "name:", "nmae:", "nmae"),
])
def test_load_fails_on_broken_files(root: Path, case: BrokenFile) -> None:
    text = case.text(root)
    (root / case.path).parent.mkdir(exist_ok=True)
    (root / case.path).write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match=case.message):
        load_ontology(root)


@pytest.mark.parametrize("dimension, folder", [("customer_state", "order_customer"), ("late_delivery_status", "order")])
def test_dimension_in_wrong_folder_is_rejected(root: Path, dimension: str, folder: str) -> None:
    path = root / "dimensions" / folder / f"{dimension}.yaml"
    path.rename(root / "dimensions" / "seller" / path.name)
    with pytest.raises(ValueError, match=f"dimensions/{folder}/{dimension}.yaml"):
        load_ontology(root)
