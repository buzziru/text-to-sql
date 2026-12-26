import argparse
import io
import re
import subprocess
import tarfile
from collections.abc import Iterator
from pathlib import Path

import yaml

TEXT_SUFFIXES = (".md", ".yaml", ".jsonl", ".json", ".py", ".sql")
RECORDS = (
    "notebooks/",
    "docs/data/data_quality.md",
    "docs/retrospectives/",
    "docs/question_checks/",
    "eval/measured/",
    ".claude/harness/CHANGELOG.md",
)
MAX_LINES = 10

type Files = dict[str, str]
type Name = tuple[str | None, str, str]


def is_target(path: str) -> bool:
    return path.endswith(TEXT_SUFFIXES) and not path.startswith(RECORDS)


def files_at(commit: str) -> Files:
    archive = subprocess.run(["git", "archive", commit], capture_output=True, check=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {
            m.name: file.read().decode("utf-8").replace("\r\n", "\n")
            for m in tar
            if is_target(m.name) and (file := tar.extractfile(m)) is not None
        }


def files_in_worktree() -> Files:
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    ).stdout.split("\0")
    return {p: Path(p).read_text(encoding="utf-8") for p in set(listed) if is_target(p) and Path(p).is_file()}


def names(node: object, owner: str | None = None) -> Iterator[Name]:
    if isinstance(node, list):
        for item in node:
            yield from names(item, owner)
    elif isinstance(node, dict):
        if "id" in node:
            owner = node["id"]
            yield node["id"], "id", node["id"]
        if "term" in node:
            yield node["term"], "term", node["term"]
        aliases = node.get("aliases", [])
        for alias in [aliases] if isinstance(aliases, str) else aliases:
            yield owner, "alias", alias["text"] if isinstance(alias, dict) else alias
        for key, value in node.items():
            if key != "aliases":
                yield from names(value, owner)


def ontology_names(files: Files) -> set[Name]:
    return {
        name
        for path, text in files.items()
        if path.startswith("ontology/") and path.endswith(".yaml")
        for name in names(yaml.safe_load(text))
    }


def removed_names(before: Files, after: Files) -> list[str]:
    return sorted({text for _, _, text in ontology_names(before) - ontology_names(after)})


def lines_with(name: str, files: Files) -> dict[str, list[int]]:
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")
    found = {}
    for path, text in sorted(files.items()):
        lines = [n for n, line in enumerate(text.splitlines(), 1) if pattern.search(line)]
        if lines:
            found[path] = lines
    return found


def related_documents(before: Files, after: Files) -> dict[tuple[str, str], list[str]]:
    documents = {path: text for path, text in after.items() if path.endswith(".md")}
    changed = {p for p, text in before.items() if p.endswith(".md") and text != after.get(p)}
    related = {}
    for path in sorted(changed):
        kept = set(after.get(path, "").splitlines())
        rewritten = "\n".join(line for line in before[path].splitlines() if line not in kept)
        for name in sorted(set(re.findall(r"`([^`\n]+)`", rewritten))):
            others = [
                p
                for p, text in sorted(documents.items())
                if p not in changed and (f"`{name}`" in text or Path(p).stem == name)
            ]
            if others:
                related[path, name] = others
    return related


def report(before: Files, after: Files) -> list[str]:
    out = []
    for name in removed_names(before, after):
        found = lines_with(name, after)
        if not found:
            continue
        out.append(f"지운 이름 '{name}'")
        many = sum(map(len, found.values())) > MAX_LINES
        for path, lines in found.items():
            out.append(f"  {path}: {len(lines)}줄" if many else f"  {path}:{','.join(map(str, lines))}")
    for (path, name), others in related_documents(before, after).items():
        out.append(f"{path}에서 바뀐 줄의 `{name}`")
        out.extend(f"  {other}" for other in others)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="HEAD")
    print("\n".join(report(files_at(parser.parse_args().base), files_in_worktree())) or "남은 곳 없음")
