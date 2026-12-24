import re
from datetime import date, timedelta
from pathlib import Path

from text_to_sql.ir import IR
from text_to_sql.ontology import load_ontology
from text_to_sql.validate import Reference, missing_ids

QUESTIONS = Path(__file__).resolve().parent.parent / "docs" / "ir_questions.md"
LOADED = load_ontology()


def month_end_ranges(node: object) -> list[str]:
    """`end`는 포함하지 않으므로 월말이면 마지막 날을 잘못 적은 것으로 본다."""
    if isinstance(node, list):
        return [end for item in node for end in month_end_ranges(item)]
    if not isinstance(node, dict):
        return []
    found = month_end_ranges(list(node.values()))
    if node.get("kind") == "time_range" and node.get("end"):
        end = str(node["end"])
        if (date.fromisoformat(end) + timedelta(days=1)).day == 1:
            found.append(end)
    return found


def parse_needs(needs: list[str]) -> set[Reference]:
    pairs = (item.partition(":") for item in needs)
    return {(kind, name) for kind, _, name in pairs}


def needs_mismatch(irs: list[IR], needs: list[str]) -> dict[str, set[Reference]]:
    missing, listed = missing_ids(irs, LOADED), parse_needs(needs)
    return {"needs에 없다": missing - listed, "needs에만 있다": listed - missing}


NO_MISMATCH = {"needs에 없다": set(), "needs에만 있다": set()}


def listed_forms() -> dict[str, set[str]]:
    section = QUESTIONS.read_text(encoding="utf-8").split("## 2.")[1].split("## 3.")[0]
    listed = {}
    for form, questions in re.findall(r"^\| ([^|]+?) \| (Q[^|]+?) \|", section, flags=re.MULTILINE):
        for part in questions.split(", "):
            first, _, last = part.partition("~")
            start = int(first[1:])
            for n in range(start, int(last[1:] if last else start) + 1):
                listed.setdefault(f"Q{n:02d}", set()).add(form)
    return listed
