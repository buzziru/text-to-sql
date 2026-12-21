import json
from pathlib import Path

import duckdb
import pytest
from test_ir import KNOWN, referenced_ids

from text_to_sql.config import DB_PATH
from text_to_sql.ir import IR

EVAL = Path(__file__).resolve().parent.parent / "eval"
SETS = {
    name: [json.loads(line) for line in (EVAL / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    for name in ("test", "dev")
}
ROWS = [row for rows in SETS.values() for row in rows]
COMPOSITE = "합성 질의"


@pytest.fixture(scope="module")
def con():
    with duckdb.connect(str(DB_PATH), read_only=True) as connection:
        yield connection


def canonical(ir):
    return json.dumps(IR.model_validate(ir).model_dump(mode="json", exclude_defaults=True), sort_keys=True)


def test_ids_are_unique_and_prefixed():
    for name, prefix in (("test", "T"), ("dev", "D")):
        ids = [row["id"] for row in SETS[name]]
        assert len(ids) == len(set(ids))
        assert all(i.startswith(prefix) for i in ids)


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_matches_kind(row):
    if row["kind"] == "reject":
        assert row["reason"] and not row["ir"] and not row["sql"]
        return
    assert row["sql"]
    if row["kind"] == "ambiguous":
        assert row["readings"]
    if row["difficulty"] == COMPOSITE:
        assert not row["ir"]
    else:
        assert len(row["ir"]) == len(row["sql"])


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_needs_list_exactly_the_missing_ids(row):
    needs = {tuple(item.split(":", 1)) for item in row["needs"]}
    refs = set().union(*(referenced_ids(IR.model_validate(ir)) for ir in row["ir"]))
    missing = {(kind, name) for kind, name in refs if name not in KNOWN[kind]}
    assert missing == needs


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_gold_sql_runs(row, con):
    for sql in row["sql"]:
        con.sql(sql).fetchall()


def test_dev_shares_no_gold_ir_with_test():
    test_irs = {canonical(ir) for row in SETS["test"] for ir in row["ir"]}
    shared = [row["id"] for row in SETS["dev"] for ir in row["ir"] if canonical(ir) in test_irs]
    assert not shared
