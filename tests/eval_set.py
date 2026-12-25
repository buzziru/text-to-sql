import json
from pathlib import Path
from typing import Any, NamedTuple

type Item = dict[str, Any]
type Rows = list[tuple[Any, ...]]


class Pair(NamedTuple):
    id: str
    position: int
    ir: Item
    sql: str


EVAL = Path(__file__).resolve().parent.parent / "eval"
SETS = {
    name: [json.loads(line) for line in (EVAL / f"{name}.jsonl").read_text(encoding="utf-8").splitlines()]
    for name in ("test", "dev", "misread")
}
ROWS = [row for rows in SETS.values() for row in rows]
PAIRS = [Pair(row["id"], i, ir, row["sql"][i]) for row in ROWS for i, ir in enumerate(row["ir"])]
