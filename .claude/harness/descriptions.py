"""차원과 지표의 이름, 별칭, 설명을 그 원천의 설명과 나란히 출력한다. id를 주지 않으면 커밋하지 않은 변경만 본다."""

import argparse
from collections.abc import Iterator
from pathlib import Path

import yaml

from stale_terms import files_at
from text_to_sql.ontology import Ontology, load_ontology

FOLDERS = ("ontology/dimensions/", "ontology/metrics/")


def items_in(files: dict[str, str]) -> dict[str, dict]:
    items = {}
    for path, text in files.items():
        if path.startswith(FOLDERS):
            content = yaml.safe_load(text)
            for item in content.get("metrics", [content]):
                items[item["id"]] = item
    return items


def changed_ids(before: dict[str, str], after: dict[str, str]) -> set[str]:
    old = items_in(before)
    return {id_ for id_, item in items_in(after).items() if item != old.get(id_)}


def sources(item: dict, ontology: Ontology) -> Iterator[tuple[str, str | None]]:
    """원천의 이름과 설명. 지표의 원천 컬럼은 같은 컬럼을 원천으로 둔 개념 속성으로 찾는다."""
    if "numerator" in item:
        for part in (item["numerator"], item["denominator"]):
            yield part, ontology.metrics[part].get("description")
        return
    source = item["source"]
    if "rule" in source:
        yield source["rule"], ontology.rules[source["rule"]].get("description")
        return
    columns = source.get("column")
    wanted = [(source.get("table"), column) for column in (columns if isinstance(columns, list) else [columns])]
    for concept in ontology.concepts.values():
        for attribute in concept["attributes"]:
            place = (attribute["source"]["table"], attribute["source"]["column"])
            if (concept["id"], attribute["id"]) == (source.get("concept"), source.get("attribute")) or place in wanted:
                yield f"{concept['id']}.{attribute['id']}", attribute.get("description")


def report(ids: set[str], ontology: Ontology) -> list[str]:
    out = []
    for item in [*ontology.dimensions.values(), *ontology.metrics.values()]:
        if item["id"] in ids:
            aliases = [alias["text"] if isinstance(alias, dict) else alias for alias in item["aliases"]]
            out.append(f"{item['id']} ({', '.join(aliases)})")
            out.append(f"  설명: {(item.get('description') or '없음').strip()}")
            out.extend(f"  원천 {name}: {(text or '없음').strip()}" for name, text in sources(item, ontology))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    ontology = load_ontology()
    paths = [path for folder in FOLDERS for path in Path(folder).glob("*.yaml")]
    now = {path.as_posix(): path.read_text(encoding="utf-8") for path in paths}
    if args.all:
        ids = set(items_in(now))
    else:
        ids = set(args.ids) or changed_ids(files_at("HEAD"), now)
    print("\n".join(report(ids, ontology)) or "바뀐 차원과 지표 없음")
