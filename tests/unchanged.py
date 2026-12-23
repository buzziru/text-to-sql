import ast
import hashlib
from pathlib import Path

MODULE_ROOTS = ("src", ".claude/hooks", ".claude/harness", "scripts", "tests")
COMMON = ("tests/conftest.py", "tests/unchanged.py", "uv.lock")
HARNESS = (
    ".claude/hooks/*.py",
    ".claude/harness/*.py",
    ".claude/harness/config.json",
    ".claude/settings.json",
    ".claude/agents/*.md",
)
BUILD = ("sql/**/*.sql",)
DATABASE = "data/database.duckdb"


def direct_imports(root: Path, path: Path) -> set[Path]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_bytes())):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names |= {node.module, *(f"{node.module}.{alias.name}" for alias in node.names)}
    files = {(root / base / name.replace(".", "/")).with_suffix(".py") for name in names for base in MODULE_ROOTS}
    return {file for file in files if file.is_file()}


def imported(root: Path, test: Path, known: dict[Path, set[Path]]) -> set[Path]:
    found: set[Path] = set()
    waiting = [test]
    while waiting:
        path = waiting.pop()
        if path not in known:
            known[path] = direct_imports(root, path)
        waiting += known[path] - found
        found |= known[path]
    return found


def inputs(root: Path, test: Path, known: dict[Path, set[Path]]) -> set[Path] | None:
    modules = imported(root, test, known)
    used = {module.relative_to(root).parts[0] for module in modules}
    if root / "src/text_to_sql/build.py" in modules:
        patterns = BUILD
    elif ".claude" in used and not used & {"src", "scripts"}:
        patterns = HARNESS
    else:
        return None
    return {test, *modules, *(path for pattern in (*COMMON, *patterns) for path in root.glob(pattern))}


def fingerprints(root: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    known: dict[Path, set[Path]] = {}
    for test in root.glob("tests/test_*.py"):
        if (paths := inputs(root, test, known)) is None:
            continue
        digest = hashlib.sha256()
        for path in sorted(paths):
            digest.update(path.relative_to(root).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
        database = root / DATABASE
        if root / "src/text_to_sql/build.py" in paths and database.is_file():
            stat = database.stat()
            digest.update(f"{stat.st_size} {stat.st_mtime_ns}".encode())
        found[test.stem] = digest.hexdigest()
    return found


def module_of(nodeid: str) -> str:
    return nodeid.split("::")[0].rsplit("/", 1)[-1].removesuffix(".py")


def skippable(nodeid: str, passed_with: dict[str, str], current: dict[str, str]) -> bool:
    return module_of(nodeid) in current and passed_with.get(nodeid) == current[module_of(nodeid)]


def updated(passed_with: dict[str, str], outcomes: dict[str, bool], current: dict[str, str]) -> dict[str, str]:
    passed = {
        nodeid: current[module_of(nodeid)]
        for nodeid, ok in outcomes.items()
        if ok and module_of(nodeid) in current
    }
    return {nodeid: known for nodeid, known in passed_with.items() if nodeid not in outcomes} | passed
