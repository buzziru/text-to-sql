import json
from pathlib import Path
from typing import NamedTuple

import pytest

import look

PYTHON = '''import os

type Item = dict[str, int]
LIMIT = 3
NAMES: list[str] = []


@decorate
def first(x: int) -> int:
    return x


class Second:
    a = 1

    @property
    def third(self) -> int:
        return 3
'''
METRICS = """metrics:
  - id: one
    source:
      id: inner
      table: t

  - id: two
    rule: one
"""
GLOSSARY = """ambiguous_terms:
  - term: 배송비 비중
    options:
      - label: a
  - term: 판매 상품 수
    question: b
"""
FACTS = """id: cep
facts:
  - id: format
    description: a

  - id: dataset
    description: b

applies_to:
  - concept: seller
"""
NOTEBOOK = {"cells": [
    {"cell_type": "markdown", "source": ["\n", "# 제목"]},
    {"cell_type": "code", "source": ["x = 1"], "outputs": [
        {"text": ["글자\n"]}, {"data": {"text/plain": ["표"], "text/html": ["<b>"]}}, {"data": {"image/png": "AAA"}},
    ]},
]}

QUESTIONS = """{"id": "D01", "sentences": ["첫 질문", "다른 말"], "sql": ["SELECT 1"]}
{"id": "D02", "sentences": ["둘째 질문"], "sql": []}
"""
ANSWERS = """{"id": "D01", "round": 1, "sentence": "첫 질문", "right": true}
{"id": "D01", "round": 2, "sentence": "첫 질문", "right": false}
"""


class Query(NamedTuple):
    file: str
    find: str | None
    places: list[str]


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    for name, text in {
        "a.py": PYTHON, "m.yaml": METRICS, "r.yaml": "id: rule\ncondition: a\n", "g.yaml": GLOSSARY, "f.yaml": FACTS,
        "n.ipynb": json.dumps(NOTEBOOK), "q.jsonl": QUESTIONS, "x.jsonl": ANSWERS,
    }.items():
        Path(name).write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("case", [
    Query("a.py", None, [
        "a.py:3-3 Item", "a.py:4-4 LIMIT", "a.py:5-5 NAMES", "a.py:8-10 first", "a.py:13-18 Second",
        "a.py:16-18 Second.third",
    ]),
    Query("m.yaml", None, ["m.yaml:2-6 one", "m.yaml:7-8 two"]),
    Query("r.yaml", None, ["r.yaml:1-2 rule"]),
    Query("g.yaml", None, ["g.yaml:2-4 배송비 비중", "g.yaml:5-6 판매 상품 수"]),
    Query("f.yaml", None, ["f.yaml:1-10 cep", "f.yaml:3-5 format", "f.yaml:6-8 dataset"]),
    Query("n.ipynb", None, ["n.ipynb 셀 0 0", "n.ipynb 셀 1 1"]),
    Query("a.py", "return x", ["a.py:8-10 first"]),
    Query("a.py", "return 3", ["a.py:13-18 Second", "a.py:16-18 Second.third"]),
    Query("n.ipynb", "표", ["n.ipynb 셀 1 1"]),
    Query("n.ipynb", "없는 말", []),
    Query("q.jsonl", None, ["q.jsonl:1 D01", "q.jsonl:2 D02"]),
    Query("x.jsonl", "right: false", ["x.jsonl:2 D01"]),
])
def test_places_point_to_the_source(folder: Path, case: Query) -> None:
    rows = [line.split("\t") for line in look.look([Path(case.file)], case.find, [])]
    assert [f"{place} {name}" for place, name, _ in rows] == case.places


def test_show_prints_only_the_chosen_ones(folder: Path) -> None:
    assert look.look([Path()], None, ["two"]) == ["== m.yaml:7-8\n7\t  - id: two\n8\t    rule: one"]
    assert look.look([Path("n.ipynb")], None, ["1"]) == ["== n.ipynb 셀 1\nx = 1\n[출력]\n글자\n\n[출력]\n표"]
    assert look.look([Path("q.jsonl")], None, ["D01"]) == [
        '== q.jsonl:1\nid: D01\nsentences: ["첫 질문", "다른 말"]\nsql: ["SELECT 1"]'
    ]
    assert len(look.look([Path("x.jsonl")], None, ["D01"])) == 2
