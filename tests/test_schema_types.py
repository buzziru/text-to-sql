import json
from collections.abc import Iterator
from typing import Annotated, Any, Literal, NamedTuple

import pytest
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from text_to_sql.baseline import SQL_RESPONSE
from text_to_sql.response import Response
from text_to_sql.schema_types import GUIDE, type_definitions


class Item(BaseModel):
    """항목."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["item"] = Field(description="종류")
    size: Annotated[int, Field(ge=1)] | None = None
    names: list[Literal["a", "b"]] = Field(default=[], min_length=1)
    marks: dict[str, bool] = {}
    children: "list[Item]" = []


def test_definition_keeps_descriptions_defaults_and_limits() -> None:
    assert type_definitions(TypeAdapter(list[Item]).json_schema()) == f"""{GUIDE}
type Response = Item[]
/** 항목. */
type Item = {{
/** 종류 */
kind: "item"
size?: integer /* 1 이상 */ | null
names?: ("a" | "b")[] /* 1개 이상 */ = []
marks?: Record<string, boolean> = {{}}
children?: Item[] = []
}}"""


class Unknown(NamedTuple):
    schema: dict[str, Any]
    key: str


@pytest.mark.parametrize("case", [
    Unknown({"type": "string", "pattern": "a"}, "pattern"),
    Unknown({"type": "array", "items": {"type": "integer", "multipleOf": 2}}, "multipleOf"),
])
def test_unknown_key_is_not_dropped_silently(case: Unknown) -> None:
    with pytest.raises(ValueError, match=case.key):
        type_definitions(case.schema)


def parts(schema: object) -> Iterator[dict[str, Any]]:
    if isinstance(schema, dict):
        yield schema
        for value in schema.values():
            yield from parts(value)
    elif isinstance(schema, list):
        for value in schema:
            yield from parts(value)


@pytest.mark.parametrize("adapter", [
    pytest.param(TypeAdapter(Response), id="ir"),
    pytest.param(SQL_RESPONSE, id="sql"),
])
def test_response_keeps_every_name_value_and_description(adapter: TypeAdapter[Any]) -> None:
    schema = adapter.json_schema()
    written = type_definitions(schema)
    for name in schema["$defs"]:
        assert f"type {name} = " in written
    for part in parts(schema):
        if isinstance(part.get("description"), str):
            assert part["description"] in written
        for value in [*part.get("enum", []), *([part["const"]] if "const" in part else [])]:
            assert json.dumps(value, ensure_ascii=False) in written
        if isinstance(part.get("properties"), dict):
            for name in part["properties"]:
                assert f"\n{name}: " in written or f"\n{name}?: " in written
