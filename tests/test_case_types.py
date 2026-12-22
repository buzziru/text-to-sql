import ast
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

TESTS = Path(__file__).resolve().parent
UNCHECKED = {"Any", "typing.Any", "object"}


def parametrize_call(node: ast.expr) -> ast.Call | None:
    if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("mark.parametrize"):
        return node
    return None


def argument_names(call: ast.Call) -> list[str]:
    names = call.args[0] if call.args else next(k.value for k in call.keywords if k.arg == "argnames")
    value: str | list[str] | tuple[str, ...] = ast.literal_eval(names)
    return [name.strip() for name in value.split(",")] if isinstance(value, str) else list(value)


def problems(source: str) -> Iterator[str]:
    tree = ast.parse(source)
    marks: dict[str, ast.Call] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and (call := parametrize_call(node.value)):
            marks |= {ast.unparse(target): call for target in node.targets}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and any(ast.unparse(b).endswith("NamedTuple") for b in node.bases):
            for field in node.body:
                if isinstance(field, ast.AnnAssign) and ast.unparse(field.annotation) in UNCHECKED:
                    yield f"{node.name}.{ast.unparse(field.target)}"
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            arguments = node.args.posonlyargs + node.args.args + node.args.kwonlyargs
            types = {a.arg: ast.unparse(a.annotation) for a in arguments if a.annotation}
            for decorator in node.decorator_list:
                if call := parametrize_call(decorator) or marks.get(ast.unparse(decorator)):
                    used = {types[name] for name in argument_names(call)}
                    if len(used) > 1 or used & UNCHECKED:
                        yield node.name


@pytest.mark.parametrize("path", sorted(TESTS.glob("test_*.py")), ids=lambda path: path.stem)
def test_cases_declare_one_type_per_value(path: Path) -> None:
    assert list(problems(path.read_text(encoding="utf-8"))) == []


class Source(NamedTuple):
    text: str
    found: list[str]


@pytest.mark.parametrize("case", [
    Source('@pytest.mark.parametrize("a, b", [("x", 1)])\ndef test_x(a: str, b: int) -> None: ...', ["test_x"]),
    Source('@pytest.mark.parametrize(("a", "b"), [("x", 1)])\ndef test_x(a: str, b: int) -> None: ...', ["test_x"]),
    Source('@pytest.mark.parametrize("a", ["x", 1])\ndef test_x(a: Any) -> None: ...', ["test_x"]),
    Source(
        'each = pytest.mark.parametrize("a, b", [("x", 1)])\n@each\ndef test_x(a: str, b: int) -> None: ...',
        ["test_x"],
    ),
    Source("class Case(NamedTuple):\n    a: str\n    b: Any", ["Case.b"]),
    Source("class Case(NamedTuple):\n    a: object", ["Case.a"]),
    Source('@pytest.mark.parametrize("a, b", [("x", "y")])\ndef test_x(a: str, b: str) -> None: ...', []),
    Source('@pytest.mark.parametrize("case", [Case("x", 1)])\ndef test_x(case: Case, tmp_path: Path) -> None: ...', []),
])
def test_untyped_cases_are_found(case: Source) -> None:
    assert list(problems(case.text)) == case.found
