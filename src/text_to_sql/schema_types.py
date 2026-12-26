"""JSON 스키마를 TypeScript 꼴의 타입 정의로 적는다. 설명, 기본값, 범위를 모두 남긴다."""

import json
from typing import Any

GUIDE = (
    "// 적지 않은 필드는 쓸 수 없다. `?`가 붙은 필드는 빼도 되고, 빼면 기본값을 쓴다. 기본값을 적지 않았으면 null이다."
)

_LIMITS = {
    "minimum": "{} 이상",
    "exclusiveMinimum": "{} 초과",
    "exclusiveMaximum": "{} 미만",
    "minItems": "{}개 이상",
    "minLength": "{}자 이상",
    "format": "{} 형식",
}
_STRUCTURE = {
    "$defs", "$ref", "additionalProperties", "anyOf", "const", "default", "description", "discriminator", "enum",
    "items", "oneOf", "properties", "required", "title", "type",
}
_NAMES = {"integer": "integer", "number": "number", "string": "string", "boolean": "boolean", "null": "null"}


def type_definitions(schema: dict[str, Any], name: str = "Response") -> str:
    """`name`과 `$defs`의 정의를 차례로 적는다. 옮길 줄 모르는 키가 있으면 `ValueError`."""
    parts = {name: {key: value for key, value in schema.items() if key != "$defs"}} | schema.get("$defs", {})
    return "\n".join([GUIDE, *(_definition(name, part) for name, part in parts.items())])


def _definition(name: str, schema: dict[str, Any]) -> str:
    return f"{_comment(schema)}type {name} = {_type(schema)}"


def _type(schema: dict[str, Any]) -> str:
    if unknown := schema.keys() - _STRUCTURE - _LIMITS.keys():
        raise ValueError(f"타입 정의로 옮길 줄 모르는 키: {', '.join(sorted(unknown))}")
    limits = ", ".join(text.format(schema[key]) for key, text in _LIMITS.items() if key in schema)
    return _shape(schema) + (f" /* {limits} */" if limits else "")


def _shape(schema: dict[str, Any]) -> str:
    if "$ref" in schema:
        return schema["$ref"].removeprefix("#/$defs/")
    if "const" in schema:
        return _json(schema["const"])
    if "enum" in schema:
        return " | ".join(map(_json, schema["enum"]))
    if options := schema.get("anyOf") or schema.get("oneOf"):
        return " | ".join(map(_type, options))
    if schema["type"] == "array":
        item = _type(schema["items"])
        return f"({item})[]" if " " in item else f"{item}[]"
    if schema["type"] == "object":
        if "properties" in schema:
            return _fields(schema)
        return f"Record<string, {_type(schema['additionalProperties'])}>"
    return _NAMES[schema["type"]]


def _fields(schema: dict[str, Any]) -> str:
    required = schema.get("required", [])
    lines = [
        f"{_comment(field)}{name}{'' if name in required else '?'}: {_type(field)}{_default(field)}"
        for name, field in schema["properties"].items()
    ]
    return "\n".join(["{", *lines, "}"])


def _default(field: dict[str, Any]) -> str:
    return "" if field.get("default") is None else f" = {_json(field['default'])}"


def _comment(schema: dict[str, Any]) -> str:
    return f"/** {schema['description']} */\n" if "description" in schema else ""


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)
