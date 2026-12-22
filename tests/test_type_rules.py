import ast
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
CODE = [p for folder in ("src", "tests", ".claude/hooks", ".claude/harness") for p in (ROOT / folder).rglob("*.py")]
UNCHECKED = {"Any", "typing.Any", "object"}
SWITCH_OFF = re.compile(r"#\s*(type:\s*ignore|pyright:|ruff:|noqa|flake8:)", re.I)
BYPASSES = {"cast", "no_type_check"}


def parametrize_call(node: ast.expr) -> ast.Call | None:
    if isinstance(node, ast.Call) and ast.unparse(node.func).endswith("mark.parametrize"):
        return node
    return None


def argument_names(call: ast.Call) -> list[str]:
    names = call.args[0] if call.args else next(k.value for k in call.keywords if k.arg == "argnames")
    value: str | list[str] | tuple[str, ...] = ast.literal_eval(names)
    return [name.strip() for name in value.split(",")] if isinstance(value, str) else list(value)


def switched_off(source: str) -> Iterator[int]:
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and SWITCH_OFF.search(token.string):
            yield token.start[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "typing" and BYPASSES & {a.name for a in node.names}:
            yield node.lineno
        if isinstance(node, ast.Attribute) and node.attr in BYPASSES and ast.unparse(node.value) == "typing":
            yield node.lineno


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


@pytest.mark.parametrize("path", CODE, ids=lambda path: path.relative_to(ROOT).as_posix())
def test_checks_are_not_switched_off(path: Path) -> None:
    assert list(switched_off(path.read_text(encoding="utf-8"))) == []


class Bypass(NamedTuple):
    text: str
    lines: list[int]


@pytest.mark.parametrize("case", [
    Bypass("a = 1\nb: str = a  # type: ignore", [2]),
    Bypass("b: str = 1  # pyright: ignore[reportAssignmentType]", [1]),
    Bypass("# pyright: basic", [1]),
    Bypass("import os  # noqa: F401", [1]),
    Bypass("# ruff: noqa", [1]),
    Bypass("from typing import Any, cast", [1]),
    Bypass("import typing\nb = typing.cast(str, 1)", [2]),
    Bypass("from typing import no_type_check", [1]),
    Bypass('sql = "SELECT cast(a AS DATE)  # noqa"', []),
    Bypass("import re  # 정규식", []),
])
def test_switched_off_checks_are_found(case: Bypass) -> None:
    assert list(switched_off(case.text)) == case.lines
