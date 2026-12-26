import argparse
import ast
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple


class Entry(NamedTuple):
    place: str
    name: str
    summary: str
    body: str


def numbered(lines: list[str], start: int, end: int) -> str:
    return "\n".join(f"{n}\t{lines[n - 1]}" for n in range(start, end + 1))


def definitions(tree: ast.Module) -> Iterator[tuple[ast.stmt, str]]:
    """맨 바깥의 문장과 클래스의 메서드. 메서드는 앞에 붙일 클래스 이름과 함께 낸다."""
    for node in tree.body:
        yield node, ""
        if isinstance(node, ast.ClassDef):
            for inner in node.body:
                if isinstance(inner, ast.FunctionDef | ast.AsyncFunctionDef):
                    yield inner, f"{node.name}."


def python_entries(path: Path) -> Iterator[Entry]:
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    for node, owner in definitions(ast.parse(source)):
        start, name = node.lineno, ""
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            start, name = min([node.lineno, *(d.lineno for d in node.decorator_list)]), node.name
        elif isinstance(node, ast.Assign):
            name = ast.unparse(node.targets[0])
        elif isinstance(node, ast.AnnAssign):
            name = ast.unparse(node.target)
        elif isinstance(node, ast.TypeAlias):
            name = ast.unparse(node.name)
        if name:
            end = node.end_lineno or start
            place, summary = f"{path.as_posix()}:{start}-{end}", lines[node.lineno - 1].strip()
            yield Entry(place, f"{owner}{name}", summary, numbered(lines, start, end))


def yaml_entries(path: Path) -> Iterator[Entry]:
    lines = path.read_text(encoding="utf-8").splitlines()
    for start, line in enumerate(lines, 1):
        if not (found := re.match(r"(?:( *)(- ))?(?:id: *(\S+)|term: *(.*\S))", line)):
            continue
        indent, item, id_, term = found.groups()
        end = len(lines)
        for n in range(start + 1, len(lines) + 1) if item else ():
            text = lines[n - 1]
            if text.strip() and len(text) - len(text.lstrip()) <= len(indent):
                end = n - 1
                break
        yield Entry(f"{path.as_posix()}:{start}-{end}", id_ or term, line.strip(), numbered(lines, start, end))


def notebook_entries(path: Path) -> Iterator[Entry]:
    for index, cell in enumerate(json.loads(path.read_text(encoding="utf-8"))["cells"]):
        source = "".join(cell["source"])
        outputs = ["".join(o.get("text") or o.get("data", {}).get("text/plain", "")) for o in cell.get("outputs", [])]
        body = "\n".join([source, *(f"[출력]\n{text}" for text in outputs if text)])
        first = next((line for line in source.splitlines() if line.strip()), "")
        yield Entry(f"{path.as_posix()} 셀 {index}", str(index), f"{cell['cell_type']}: {first}", body)


def jsonl_entries(path: Path) -> Iterator[Entry]:
    """평가셋의 문항과 측정 결과의 답. 한 문항을 여러 번 잰 결과는 이름이 같다."""
    for number, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        if not line:
            continue
        row = json.loads(line)
        body = "\n".join(
            f"{key}: {value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)}"
            for key, value in row.items()
        )
        summary = row.get("sentence") or next(iter(row.get("sentences", ())), line)
        yield Entry(f"{path.as_posix()}:{number}", str(row.get("id", number)), summary, body)


READERS = {".py": python_entries, ".yaml": yaml_entries, ".ipynb": notebook_entries, ".jsonl": jsonl_entries}


def entries(paths: list[Path]) -> Iterator[Entry]:
    for path in paths:
        for file in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if file.suffix in READERS:
                yield from READERS[file.suffix](file)


def look(paths: list[Path], find: str | None, show: list[str]) -> list[str]:
    found = list(entries(paths))
    if show:
        return [f"== {e.place}\n{e.body}" for e in found if e.name in show]
    if find:
        pattern = re.compile(find, re.I)
        found = [e for e in found if pattern.search(e.name) or pattern.search(e.body)]
    return [f"{e.place}\t{e.name}\t{e.summary[:100]}" for e in found]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="파이썬 정의, 온톨로지 항목, 노트북 셀, 평가셋 문항을 찾는다")
    parser.add_argument("paths", nargs="+", type=Path, help="파일이나 폴더(.py, .yaml, .ipynb, .jsonl)")
    parser.add_argument("--find", help="이름이나 본문에서 찾을 정규식")
    parser.add_argument("--show", nargs="+", default=[], help="본문을 볼 이름(메서드는 클래스.메서드), id, 셀 번호")
    args = parser.parse_args()
    text = "\n".join(look(args.paths, args.find, args.show)) or "찾은 것 없음"
    sys.stdout.buffer.write(f"{text}\n".encode())
