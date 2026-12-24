"""차원과 지표의 별칭과 설명을 그 원천의 설명과 나란히 출력한다. id를 주지 않으면 커밋하지 않은 변경만 본다."""

import argparse
from collections.abc import Iterator

import yaml

from stale_terms import files_at, files_in_worktree
from text_to_sql.ontology import Ontology, load_ontology

FOLDERS = ("ontology/dimensions/", "ontology/metrics/")

type Source = tuple[str, str | None]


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


def attributes_of(table: str, column: str, grain: str, ontology: Ontology) -> list[Source]:
    """컬럼과 이름이 같은 개념 속성. 여럿이면 테이블까지 같은 것, 지표의 grain 개념에 있는 것 순으로 고른다."""
    same = [
        (concept["id"], attribute)
        for concept in ontology.concepts.values()
        for attribute in concept["attributes"]
        if attribute["source"]["column"] == column
    ]
    exact = [(id_, a) for id_, a in same if a["source"]["table"] == table]
    in_grain = [(id_, a) for id_, a in same if id_ == grain]
    return [(f"{id_}.{a['id']}", a.get("description")) for id_, a in exact or in_grain or same]


def sources(item: dict, ontology: Ontology) -> Iterator[Source]:
    """원천 속성이나 규칙, 비율의 분자와 분모, 기본 조건의 규칙을 이름과 설명으로 낸다."""
    for part in (item.get("numerator"), item.get("denominator")):
        if part:
            yield part, ontology.metrics[part].get("description")
    source = item.get("source", {})
    if "attribute" in source:
        for attribute in ontology.concepts[source["concept"]]["attributes"]:
            if attribute["id"] == source["attribute"]:
                yield f"{source['concept']}.{attribute['id']}", attribute.get("description")
    if "column" in source:
        for column in source["column"] if isinstance(source["column"], list) else [source["column"]]:
            found = attributes_of(source["table"], column, item["grain"]["concept"], ontology)
            yield from found or [(f"{source['table']}.{column}", "이어진 속성을 찾지 못함")]
    for ref in [source, *item.get("default_filters", [])]:
        if "rule" in ref:
            yield ref["rule"], ontology.rules[ref["rule"]].get("description")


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
    now = files_in_worktree()
    known = set(items_in(now))
    if unknown := set(args.ids) - known:
        parser.error(f"없는 id: {', '.join(sorted(unknown))}")
    ids = known if args.all else set(args.ids) or changed_ids(files_at("HEAD"), now)
    print("\n".join(report(ids, load_ontology())) or "바뀐 차원과 지표 없음")
