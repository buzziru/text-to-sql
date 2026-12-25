"""차원과 지표의 별칭과 설명을 그 원천의 설명과 나란히 출력한다. id를 주지 않으면 커밋하지 않은 변경만 본다."""

import argparse

import yaml

from stale_terms import files_at, files_in_worktree
from text_to_sql.catalog import sources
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


def report(ids: set[str], ontology: Ontology) -> list[str]:
    out = []
    for item in [*ontology.dimensions.values(), *ontology.metrics.values()]:
        if item.id in ids:
            aliases = [alias if isinstance(alias, str) else alias.text for alias in item.aliases]
            out.append(f"{item.id} ({', '.join(aliases)})")
            out.append(f"  설명: {(item.description or '없음').strip()}")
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
