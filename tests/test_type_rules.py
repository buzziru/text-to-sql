import ast
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

import conftest
import pytest

ROOT = Path(__file__).resolve().parent.parent
CODE = [p for folder in ("src", "tests", ".claude/hooks", ".claude/harness") for p in (ROOT / folder).rglob("*.py")]
SWITCH_OFF = re.compile(r"#\s*(type:\s*ignore|pyright:|ruff:|noqa|flake8:)", re.I)
BYPASSES = {"cast", "no_type_check"}

type Item = dict[str, Any]
type MixedAlias = tuple[str, Item]


class Typed(NamedTuple):
    a: str
    b: Item


class Loose(NamedTuple):
    a: str
    b: Any


def switched_off(source: str) -> Iterator[int]:
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and SWITCH_OFF.search(token.string):
            yield token.start[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and node.module == "typing" and BYPASSES & {a.name for a in node.names}:
            yield node.lineno
        if isinstance(node, ast.Attribute) and node.attr in BYPASSES and ast.unparse(node.value) == "typing":
            yield node.lineno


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


class Declaration(NamedTuple):
    hints: dict[str, object]
    found: list[str]


@pytest.mark.parametrize("case", [
    Declaration({"a": str, "b": int}, ["a, b"]),
    Declaration({"a": tuple[str, int]}, ["a"]),
    Declaration({"a": MixedAlias}, ["a"]),
    Declaration({"a": Any}, ["a"]),
    Declaration({"a": object}, ["a"]),
    Declaration({"a": Loose}, ["a.b"]),
    Declaration({"a": str, "b": str}, []),
    Declaration({"a": tuple[str | int, ...]}, []),
    Declaration({"a": Item}, []),
    Declaration({"a": Typed}, []),
])
def test_untyped_cases_are_found(case: Declaration) -> None:
    assert conftest.untyped_cases(case.hints, case.hints) == case.found


MARKS = """
import pytest

mixed = pytest.mark.parametrize("a, b", [("x", 1)])

def each(values):
    return pytest.mark.parametrize("a", values)

"""


@pytest.mark.parametrize("test", [
    '@pytest.mark.parametrize(("a", "b"), [("x", 1)])\ndef test_x(a: str, b: int) -> None: ...',
    '@pytest.mark.parametrize(argnames="a, b", argvalues=[("x", 1)])\ndef test_x(a: str, b: int) -> None: ...',
    "@mixed\ndef test_x(a: str, b: int) -> None: ...",
    "@each(['x', 1])\ndef test_x(a: object) -> None: ...",
])
def test_collection_stops_however_the_mark_is_written(pytester: pytest.Pytester, test: str) -> None:
    pytester.makeconftest(Path(conftest.__file__).read_text(encoding="utf-8"))
    pytester.makepyfile(MARKS + test)
    result = pytester.runpytest()
    result.assert_outcomes(errors=1)
    result.stdout.fnmatch_lines(["*사례의 타입 선언이*"])


def test_typed_cases_are_collected(pytester: pytest.Pytester) -> None:
    pytester.makeconftest(Path(conftest.__file__).read_text(encoding="utf-8"))
    pytester.makepyfile(MARKS + "@each(['x', 'y'])\ndef test_x(a: str) -> None: ...")
    pytester.runpytest().assert_outcomes(passed=2)
